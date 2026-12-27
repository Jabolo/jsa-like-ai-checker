"""Public metadata adapters with synthetic fixtures only. No live network in tests."""

from argparse import ArgumentParser
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from jsa.research import discovery as d


def oai(
    ident="123456789/42",
    rights="http://creativecommons.org/licenses/by/3.0/pl/",
    year="2018",
    lang="pl",
    kind="info:eu-repo/semantics/masterThesis",
    access="info:eu-repo/semantics/openAccess",
    more="",
):
    return f"""<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
    <ListRecords>
    <record><header><identifier>oai:open.icm.edu.pl:{ident}</identifier>
        <setSpec>col_123456789_521</setSpec></header>
    <metadata><dc>
        <title>SECRET</title><creator>SECRET</creator><contributor>SECRET</contributor>
        <description>SECRET @invalid</description><date>2025-01-01T10:00:00Z</date>
        <date>{year}</date><language>{lang}</language><type>{kind}</type>
        <rights>{access}</rights><rights>{rights}</rights>
    </dc></metadata></record>
    <resumptionToken>{more}</resumptionToken>
    </ListRecords></OAI-PMH>""".encode()


def graph(key="11199/7", access="c_abf2", institution=d.WSB_KEY, lang="pol"):
    item = dict(
        type="Master thesis",
        publicationDate="2017-01-01",
        pids=[dict(scheme="handle", value=key)],
        accessRight=dict(code=access),
        hostedBy=dict(key=institution),
        urls=["SECRET"],
    )
    return dict(
        language=dict(code=lang),
        instances=[item],
        publicationDate="2017-01-01",
        subjects=[dict(subject=dict(scheme="FOS", value="0502 economics and business"))],
        authors=["SECRET"],
        mainTitle="SECRET",
        descriptions=["SECRET"],
    )


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.p = ArgumentParser()
        d.register(self.p.add_subparsers())
        self.path = self.home / "sources" / "theses.jsonl"

    def run_catalog(self, *argv):
        args = self.p.parse_args(["discover", "--json", *argv])
        return args.handler(args, self.home)

    def test_oai_allowlist_and_dedup(self):
        rows, token = d.oai_page(oai(more="opaque"), d.ICM, "col_123456789_521")
        self.assertEqual(len(rows), 1)
        self.assertEqual(token, "opaque")
        self.assertEqual(rows[0]["license"], "CC-BY")
        self.assertEqual(rows[0]["year"], 2018)
        self.assertTrue(rows[0]["record_url"].endswith("/handle/" + rows[0]["source_id"]))
        self.assertEqual(rows[0]["rights_status"], "unverified")
        self.assertNotIn("SECRET", json.dumps(rows))
        for bad in [
            dict(lang="en"),
            dict(access="closed"),
            dict(ident="../restricted"),
            dict(year="2019</date><date>2018"),
            dict(kind="bachelorThesis"),
        ]:
            self.assertFalse(d.oai_page(oai(**bad), d.ICM, "col_123456789_521")[0])
        self.assertFalse(d.oai_page(oai(), d.ICM, "col_123456789_1354")[0])
        with self.assertRaises(ValueError):
            d.oai_page(b"<!DOCTYPE OAI-PMH>" + oai(), d.ICM, "col_123456789_521")
        self.assertEqual(d.licence("https://creativecommons.org/publicdomain/zero/1.0/")[0], "CC0")
        for claim in [
            "https://creativecommons.org.attacker/licenses/by/3.0/pl/",
            "http://creativecommons.org/licenses/by/3.0/pl/?q=SECRET",
            "open access",
        ]:
            self.assertEqual(d.licence(claim), ("unknown", None))

    def test_graph_filters(self):
        rows = list(
            d.graph_rows(
                [
                    graph(),
                    graph(lang="eng"),
                    graph(institution="unknown"),
                    graph(access="restricted"),
                    graph(key="11199/7/private.pdf"),
                ]
            )
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["discipline"], "economics")
        self.assertEqual(rows[0]["license"], "unknown")
        self.assertNotIn("SECRET", json.dumps(rows))
        ambiguous = graph()
        ambiguous["instances"] += graph(key="11199/8")["instances"]
        self.assertFalse(list(d.graph_rows([ambiguous])))

    @patch.object(d.PublicMetadata, "fetch")
    def test_provider_pagination(self, fetch):
        client = d.PublicMetadata()
        with patch.object(d, "ICM_SETS", ("521",)):
            fetch.side_effect = [oai(more="page2"), oai(ident="123456789/48")]
            pages = list(d.oai_pages(client, d.ICM))
            self.assertEqual(len(pages), 2)
            self.assertEqual(
                fetch.call_args.args[1], dict(verb="ListRecords", resumptionToken="page2")
            )
        fetch.side_effect = [json.dumps(dict(header=dict(numFound=101), results=[graph()]))] * 2
        self.assertEqual(len(list(d.graph_pages(client, 2012, 2021))), 2)
        query = fetch.call_args.args[1]
        self.assertEqual(query["page"], 2)
        self.assertIn("toPublicationYear:2021", query["filter"])
        self.assertNotIn("authors", query["select"])

    @patch.object(d.PublicMetadata, "fetch", side_effect=AssertionError("network"))
    def test_catalog_filters_local_replay_permissions(self, fetch):
        snap = self.home / "source.jsonl"

        def item(key, yr, claim="http://creativecommons.org/licenses/by/3.0/pl/"):
            return dict(
                handle="123456789/" + key, year=yr, set="col_123456789_521", license_url=claim
            )

        snap.write_text(
            "\n".join(
                json.dumps(x)
                for x in [
                    item("1", 2016),
                    item("2", 2019, None),
                    item("3", 2022),
                    item("4", 2010),
                    item("1", 2016),
                ]
            )
        )
        result = self.run_catalog(
            "--source", "open-icm", "--license", "CC-BY", "--icm-snapshot", str(snap)
        )
        self.assertEqual((result["records"], result["added"]), (1, 1))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        before = self.path.read_bytes()
        replay = self.run_catalog("--fetch-public-metadata", "--limit", "1")
        self.assertEqual(replay["added"], 0)
        self.assertEqual(before, self.path.read_bytes())
        fetch.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_catalog("--fetch-public-metadata", "--year-from", "2017")
        with self.assertRaises(ValueError):
            self.run_catalog("--catalog", "../../private")
        with self.assertRaises(ValueError):
            self.run_catalog("--year-to", "2000")
        other = self.path.with_name("test.jsonl")
        other.symlink_to(snap)
        with self.assertRaises(ValueError):
            self.run_catalog("--fetch-public-metadata", "--catalog", "test")

    def test_partial_run_replays_safely(self):
        with (
            patch.object(d, "ICM_SETS", ("521",)),
            patch.object(
                d.PublicMetadata, "fetch", side_effect=[oai(more="page2"), RuntimeError("busy")]
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                self.run_catalog("--fetch-public-metadata", "--source", "open-icm", "--limit", "2")
        self.assertEqual(len(self.path.read_text().splitlines()), 1)
        with (
            patch.object(d, "ICM_SETS", ("521",)),
            patch.object(
                d.PublicMetadata,
                "fetch",
                side_effect=[oai(more="page2"), oai(ident="123456789/44")],
            ),
        ):
            result = self.run_catalog(
                "--fetch-public-metadata", "--source", "open-icm", "--limit", "2"
            )
        self.assertEqual((result["added"], result["records"]), (1, 2))

    def test_selection_deterministic(self):
        by = d.icm_row("123456789/42", "521", 2016, "CC BY")
        others = [d.icm_row("123456789/" + str(i), "521", 2016, None) for i in range(10)]
        wsb = list(d.graph_rows([graph()]))[0]
        self.assertEqual(d.balanced([*others, wsb, by], 2), [by, wsb])
        self.assertEqual(d.balanced([by, wsb, *others], 2), [by, wsb])

    @patch.object(d.time, "sleep")
    def test_bounded_request(self, sleep):
        client = d.PublicMetadata()
        with self.assertRaises(ValueError):
            client.fetch("https://example.invalid", {})
        with patch.object(
            client, "open", side_effect=HTTPError("hidden", 429, "busy", {}, io.BytesIO())
        ) as get:
            with self.assertRaisesRegex(RuntimeError, "429"):
                client.fetch(d.GRAPH, {})
            get.assert_called_once()
            self.assertFalse(sleep.called)
        self.assertIsNone(d.NoRedirect().redirect_request(None))

    @patch.object(d.PublicMetadata, "fetch", side_effect=AssertionError("network"))
    def test_default_does_not_read_write_or_fetch(self, fetch):
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(self.run_catalog()["mode"], "plan")
        self.assertFalse(self.path.parent.exists())
        self.path.parent.mkdir()
        self.path.write_text("invalid data which must never be read")
        self.assertEqual(self.run_catalog("--source", "openaire")["records"], 0)
        self.assertEqual(self.path.read_text(), "invalid data which must never be read")
        with self.assertRaises(ValueError):
            self.run_catalog("--icm-snapshot", "missing-file")
        fetch.assert_not_called()
