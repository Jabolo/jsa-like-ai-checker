"""Small public catalogue of thesis candidates. Never download a thesis or grant rights."""

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from lxml import etree

ICM = "https://open.icm.edu.pl/server/oai/request"
UAM = "https://repozytorium.amu.edu.pl/server/oai/request"
GRAPH = "https://api.openaire.eu/graph/v4/research-products"
WSB_KEY = "opendoar____::7f7c351ee977c765aa8cd5c7020bc38f"
GRAPH_FIELDS = (
    "id,language.code,publicationDate,instances.hostedBy.key,instances.pids,"
    "instances.type,instances.license,instances.publicationDate,"
    "instances.accessRight.code,subjects.FOS"
)
# Public OAI collections. Only narrowly identified affiliations are kept.
ICM_SETS = (
    "1354",
    "521",
    "544",
    "1221",
    "8299",
    "15924",
    "13024",
    "13031",
    "13019",
    "13007",
    "13013",
)
UW_POLISH = {"521", "544", "13024", "13031", "13019", "13013"}
UAM_SETS = {"24431": "humanities", "6275": "social", "10501": "humanities"}
ALL = ("open-icm", "uam", "openaire")
CC = ("CC0", "CC-BY", "CC-BY-SA", "CC-BY-NC", "CC-BY-NC-SA", "CC-BY-ND", "CC-BY-NC-ND")
MAX_RESPONSE = 5 * 1024 * 1024
MAX_PAGES = 10


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicMetadata:
    """Fixed endpoints only. No account, cookies, credentials, cross-host redirects or file requests."""

    def __init__(self):
        self.open = build_opener(NoRedirect()).open
        self.next_request = {}

    def fetch(self, endpoint, query):
        if endpoint not in (ICM, UAM, GRAPH):
            raise ValueError("Nieznany dostawca metadanych.")
        request = Request(
            endpoint + "?" + urlencode(query), headers={"User-Agent": "JSA-ResearchMetadata/1.0"}
        )
        for attempt in range(3):
            wait = self.next_request.get(endpoint, 0) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.next_request[endpoint] = time.monotonic() + (61 if endpoint == GRAPH else 3)
            try:
                with self.open(request, timeout=40) as response:
                    expected = (
                        ("application/json",)
                        if endpoint == GRAPH
                        else ("text/xml", "application/xml")
                    )
                    if response.headers.get_content_type() not in expected:
                        raise ValueError("Nieoczekiwany format odpowiedzi metadanych.")
                    body = response.read(MAX_RESPONSE + 1)
                    if len(body) > MAX_RESPONSE:
                        raise ValueError("Zbyt duża odpowiedź metadanych.")
                    return body
            except HTTPError as exc:
                exc.close()
                if (
                    exc.code not in (502, 503, 504)
                    or exc.headers.get("Retry-After")
                    or attempt == 2
                ):
                    raise RuntimeError(
                        f"Błąd usługi metadanych HTTP {exc.code}. Spróbuj później."
                    ) from None
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise RuntimeError(
                        "Nie udało się pobrać metadanych. Spróbuj później."
                    ) from None


def licence(value):
    """Allow only exact Creative Commons URL patterns or plain licence family labels."""
    if not isinstance(value, str):
        return "unknown", None
    match = re.fullmatch(
        r"https?://creativecommons\.org/(licenses/(by(?:-nc)?(?:-sa|-nd)?)|publicdomain/zero)"
        r"/[1-4]\.[05]/(?:[a-z]{2}/)?",
        value,
    )
    if match:
        return ("CC-" + match[2].upper() if match[2] else "CC0"), value
    family = value.replace(" ", "-").upper()
    return (family if family in CC else "unknown"), None


def record(source, key, year, institution, discipline, claim):
    kind, url = licence(claim)
    prefix = {
        "open-icm": "https://open.icm.edu.pl/handle/",
        "uam": "https://repozytorium.amu.edu.pl/handle/",
        "openaire": "https://hdl.handle.net/",
    }[source]
    return dict(
        source=source,
        source_id=key,
        record_url=prefix + key,
        year=year,
        degree="master",
        institution=institution,
        language="pl",
        discipline=discipline,
        license=kind,
        license_url=url,
        rights_status="unverified",
        retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def icm_row(key, collection, year, claim):
    group = collection.removeprefix("col_123456789_")
    if group not in ICM_SETS or not re.fullmatch(r"123456789/\d+", key) or type(year) is not int:
        raise ValueError("Niepoprawny rekord OPEN ICM.")
    known = group in UW_POLISH
    return record(
        "open-icm",
        key,
        year,
        "uw" if known else "unknown",
        "humanities" if known else "unknown",
        claim,
    )


def oai_page(body, endpoint, collection):
    root = etree.fromstring(body, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    if (
        root.getroottree().docinfo.doctype
        or root.tag != "{http://www.openarchives.org/OAI/2.0/}OAI-PMH"
    ):
        raise ValueError("Nieprawidłowy dokument OAI-PMH.")
    error = root.find("{*}error")
    if error is not None and error.get("code") == "noRecordsMatch":
        return [], None
    listing = root.find("{*}ListRecords")
    if listing is None or error is not None:
        raise ValueError("Brak wyników ListRecords lub błąd OAI-PMH.")
    rows = []
    for item in listing.findall("{*}record"):
        header = item.find("{*}header")
        fields = item.find("{*}metadata/{*}dc")
        if header is None or fields is None or header.get("status") == "deleted":
            continue
        if collection not in [s.text for s in header.findall("{*}setSpec")]:
            continue

        def values(name):
            return {(v.text or "").strip() for v in fields.findall("{*}" + name)}

        if not values("type") & {"info:eu-repo/semantics/masterThesis", "master thesis"}:
            continue
        if values("language") != {"pl"} or "info:eu-repo/semantics/openAccess" not in values(
            "rights"
        ):
            continue
        # Ignore accession and modification timestamps. A catalogue year is not proof of defence.
        years = {int(d[:4]) for d in values("date") if re.fullmatch(r"\d{4}(?:-\d{2}){0,2}", d)}
        if len(years) != 1:
            continue
        key = (header.findtext("{*}identifier") or "").removeprefix(
            "oai:" + urlsplit(endpoint).hostname + ":"
        )
        claims = [v for v in values("rights") if licence(v)[0] != "unknown"]
        claim = claims[0] if len(claims) == 1 else None
        if endpoint == ICM and re.fullmatch(r"123456789/\d+", key):
            rows.append(icm_row(key, collection, years.pop(), claim))
        elif endpoint == UAM and re.fullmatch(r"10593/\d+", key):
            rows.append(
                record("uam", key, years.pop(), "uam", UAM_SETS[collection.split("_")[-1]], claim)
            )
    return rows, listing.findtext("{*}resumptionToken")


def oai_pages(client, endpoint):
    ids, prefix = (ICM_SETS, "col_123456789_") if endpoint == ICM else (UAM_SETS, "col_10593_")
    for group in ids:
        collection = prefix + group
        query = dict(verb="ListRecords", metadataPrefix="oai_dc", set=collection)
        for _ in range(MAX_PAGES):
            rows, token = oai_page(client.fetch(endpoint, query), endpoint, collection)
            yield rows
            if not token:
                break
            if len(token) > 1024:
                raise ValueError("Zbyt długi token OAI-PMH.")
            query = dict(verb="ListRecords", resumptionToken=token)
        else:
            raise RuntimeError("Przekroczono limit stron OAI-PMH.")


def field(subjects):
    codes = {
        entry["subject"]["value"].split(" ")[0]
        for entry in subjects
        if entry.get("subject", {}).get("scheme") == "FOS" and entry["subject"].get("value")
    }
    mapping = {
        "01": "science",
        "02": "engineering",
        "03": "life_sciences",
        "04": "life_sciences",
        "05": "social",
        "06": "humanities",
        "0502": "economics",
        "0505": "law",
        "0209": "life_sciences",
        "0102": "computer_science",
        "0104": "chemistry",
    }
    for code in sorted(codes, key=lambda x: (-len(x), x)):
        if code in mapping:
            return mapping[code]
    return "unknown"


def graph_rows(results):
    for item in results:
        if item.get("language", {}).get("code") != "pol":
            continue
        year = str(item.get("publicationDate"))[:4]
        if not re.fullmatch(r"\d{4}", year):
            continue
        entries = [
            x for x in item.get("instances", []) if x.get("hostedBy", {}).get("key") == WSB_KEY
        ]
        if not entries or any(x.get("type") != "Master thesis" for x in entries):
            continue
        open_items = [
            x
            for x in entries
            if x.get("accessRight", {}).get("code") == "c_abf2"
            and str(x.get("publicationDate"))[:4] == year
        ]
        keys = {
            p["value"]
            for x in open_items
            for p in x.get("pids", [])
            if p.get("scheme") == "handle" and re.fullmatch(r"11199/\d+", p.get("value", ""))
        }
        if len(keys) == 1:
            claims = {i["license"] for i in open_items if i.get("license")}
            yield record(
                "openaire",
                keys.pop(),
                int(year),
                "wsb-nlu",
                field(item.get("subjects", [])),
                claims.pop() if len(claims) == 1 else None,
            )


def graph_pages(client, start, end):
    filters = (
        f"language:Polish,fromPublicationYear:{start},toPublicationYear:{end},"
        f"instanceType:Master thesis,accessRight:Open Access,instances.hostedBy.key:{WSB_KEY}"
    )
    for page in range(1, MAX_PAGES + 1):
        query = dict(
            filter=filters,
            select=GRAPH_FIELDS,
            sort="publicationDate:desc",
            page_size=100,
            page=page,
        )
        result = json.loads(client.fetch(GRAPH, query))
        yield list(graph_rows(result["results"]))
        if page * 100 >= result["header"]["numFound"]:
            return
    raise RuntimeError("Przekroczono limit stron OpenAIRE Graph.")


def balanced(rows, limit):
    """Priority to CC BY/CC0, then to underrepresented institutions, fields and years."""
    pool = list(rows)
    selected, institutions, disciplines, years = [], Counter(), Counter(), Counter()

    def rank(r):
        return (
            r["license"] not in ("CC0", "CC-BY"),
            institutions[r["institution"]],
            disciplines[r["discipline"]],
            years[r["year"]],
            r["license"] == "unknown",
            r["source_id"],
        )

    while pool and len(selected) < limit:
        chosen = min(pool, key=rank)
        pool.remove(chosen)
        selected.append(chosen)
        institutions[chosen["institution"]] += 1
        disciplines[chosen["discipline"]] += 1
        years[chosen["year"]] += 1
    return selected


def publish(path, rows):
    """Atomic replacement of this metadata catalogue only. Never write raw API payloads."""
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as out:
        try:
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def handler(args, root):
    if not (
        1800 <= args.year_from <= args.year_to <= datetime.now().year and 1 <= args.limit <= 2000
    ):
        raise ValueError("Sprawdź zakres lat i limit 1–2000.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", args.catalog):
        raise ValueError("Nieprawidłowa nazwa katalogu.")
    providers = ALL if args.source == "all" else (args.source,)
    if args.icm_snapshot and "open-icm" not in providers:
        raise ValueError("Migawka OPEN ICM wymaga źródła open-icm.")
    if not args.fetch_public_metadata:
        if not args.icm_snapshot:
            # Even previously persisted candidates require an explicit operation.
            return dict(
                mode="plan",
                sources=list(providers),
                year_from=args.year_from,
                year_to=args.year_to,
                language=args.language,
                license=args.license or [],
                limit=args.limit,
                network=False,
                records=0,
                added=0,
                rights_status="unverified",
                message="Bez dostępu do plików i sieci. Pobieranie wymaga --fetch-public-metadata.",
            )
        if args.source != "open-icm":
            raise ValueError("Lokalny import migawki wymaga --source open-icm.")
    folder = Path(root) / "sources"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / (args.catalog + ".jsonl")
    if path.is_symlink() or folder.is_symlink():
        raise ValueError("Dowiązania katalogu są niedozwolone.")

    def accepts(row):
        return (
            args.year_from <= row["year"] <= args.year_to
            and row["language"] == args.language
            and row["source"] in providers
            and (not args.license or row["license"] in args.license)
        )

    rows = {}
    if path.exists():
        fields = set(icm_row("123456789/1", "521", 2015, None))
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if set(r) != fields or r["rights_status"] != "unverified" or not accepts(r):
                raise ValueError(
                    "Katalog ma inny zakres lub schemat. Wybierz nową nazwę --catalog."
                )
            rows[r["record_url"]] = r
        if len(rows) > args.limit:
            raise ValueError("Użyj nowej nazwy --catalog dla mniejszej próby.")
    old = set(rows)
    client = PublicMetadata()

    def pages():
        if "open-icm" in providers:
            if args.icm_snapshot:
                with args.icm_snapshot.open(encoding="utf-8") as file:
                    snapshot = [json.loads(line) for line in file]
                yield [
                    icm_row(r["handle"], r["set"], r["year"], r["license_url"]) for r in snapshot
                ]
            else:
                yield from oai_pages(client, ICM)
        if "uam" in providers:
            yield from oai_pages(client, UAM)
        if "openaire" in providers:
            yield from graph_pages(client, args.year_from, args.year_to)

    if len(rows) < args.limit:
        try:
            for page in pages():
                for r in page:
                    if accepts(r):
                        rows.setdefault(r["record_url"], r)
        except (Exception, KeyboardInterrupt):
            if len(rows) > len(old):
                # Retain partial progress; replay pages against the same source IDs on restart.
                publish(path, balanced(rows.values(), args.limit - 1))
            raise
        selected = balanced(rows.values(), args.limit)
        publish(path, selected)
    else:
        selected = list(rows.values())
    return dict(
        path=str(path),
        records=len(selected),
        added=sum(r["record_url"] not in old for r in selected),
        by_license=dict(Counter(r["license"] for r in selected)),
        by_institution=dict(Counter(r["institution"] for r in selected)),
        by_discipline=dict(Counter(r["discipline"] for r in selected)),
        by_year=dict(Counter(r["year"] for r in selected)),
        attribution="OPEN ICM, AMUR, OpenAIRE Graph (CC BY metadata).",
        rights_status="unverified",
    )


def register(subparsers):
    parser = subparsers.add_parser(
        "discover", help="Publiczne metadane prac, bez pobierania tekstu"
    )
    parser.add_argument(
        "--fetch-public-metadata",
        action="store_true",
        help="Jawnie zezwól na zapytania do wybranych publicznych API metadanych",
    )
    parser.add_argument("--source", choices=("all", *ALL), default="all")
    parser.add_argument("--year-from", type=int, default=2012)
    parser.add_argument("--year-to", type=int, default=2021)
    parser.add_argument("--language", choices=("pl",), default="pl")
    parser.add_argument("--license", choices=(*CC, "unknown"), action="append")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--catalog", default="theses", help="Nazwa pliku JSONL bez rozszerzenia")
    parser.add_argument(
        "--icm-snapshot", type=Path, help="Lokalne, zminimalizowane metadane OPEN ICM"
    )
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(handler=handler)
