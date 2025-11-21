from fastapi import FastAPI, Body
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import re

app = FastAPI(title="MM Purchasing Remediator (SAP Note 1803189) – Reference A Style")

# ------------------------------------------------------------
# Reference mappings (1803189)
# ------------------------------------------------------------

# Classic -> Enjoy (Transactions)
TXN_MAP: Dict[str, List[str]] = {
    # PO transactions
    "ME21": ["ME21N"],
    "ME22": ["ME22N"],
    "ME23": ["ME23N"],
    "ME24": ["ME21N", "ME22N"],        # release/check -> use ME21N/ME22N depending on need
    "ME25": ["ME21N"],                 # create with acct asst -> use Hold in ME21N
    "ME27": ["ME21N"],                 # PO w/o material -> ME21N
    "ME28": ["ME29N"],                 # PO release -> ME29N
    # PR transactions
    "ME51": ["ME51N"],
    "ME52": ["ME52N"],
    "ME53": ["ME53N"],
    "ME54": ["ME54N"],
    "ME59": ["ME59N"],
}

# BAPI & FM replacements
BAPI_MAP: Dict[str, Dict[str, Any]] = {
    # PO BAPIs
    "BAPI_PO_CREATE": {"new": "BAPI_PO_CREATE1", "note": "Use Enjoy PO BAPI."},
    "BAPI_PO_GETDETAIL": {"new": "BAPI_PO_GETDETAIL1", "note": "Use Enjoy PO BAPI."},
    # PR BAPIs
    "BAPI_REQUISITION_CREATE": {"new": "BAPI_PR_CREATE", "note": "Use PR Enjoy BAPI."},
    "BAPI_REQUISITION_CHANGE": {"new": "BAPI_PR_CHANGE", "note": "Use PR Enjoy BAPI."},
    "BAPI_REQUISITION_DELETE": {"new": "BAPI_PR_CHANGE", "note": "Delete via CHANGE in Enjoy BAPI."},
    "BAPI_REQUISITION_GETDETAIL": {"new": "BAPI_PR_GETDETAIL", "note": "Use PR Enjoy BAPI."},
}

# IDoc input function modules
IDOC_MAP: Dict[str, Dict[str, Any]] = {
    "IDOC_INPUT_PORDCR": {"new": "IDOC_INPUT_PORDCR1", "note": "Use new PO IDoc FM (BUS2012)."},
    # PORDCH exists as the change FM; ensure BUS2012 version is used (name may be the same)
    "IDOC_INPUT_PORDCH": {"new": "IDOC_INPUT_PORDCH", "note": "Ensure BUS2012 version is used."},
    "IDOC_INPUT_PREQCR": {"new": "IDOC_INPUT_PREQCR1", "note": "Use new PR IDoc FM (BUS2105)."},
}

# Archiving reports (ECC 6.0 EhP4+ -> *70; older *47/*30 obsolete)
ARCHIVE_REPORT_MAP: Dict[str, Dict[str, Any]] = {
    # MM_EKKO
    "RM06EV47": {"new": "RM06EV70", "obj": "MM_EKKO"},
    "RM06EW47": {"new": "RM06EW70", "obj": "MM_EKKO"},
    "RM06ED47": {"new": "RM06ED70", "obj": "MM_EKKO"},
    # MM_EBAN
    "RM06BV47": {"new": "RM06BV70", "obj": "MM_EBAN"},
    "RM06BW47": {"new": "RM06BW70", "obj": "MM_EBAN"},
    "RM06BD47": {"new": "RM06BD70", "obj": "MM_EBAN"},
    # MM_EINA
    "RM06IW47": {"new": "RM06IW70", "obj": "MM_EINA"},
    "RM06ID47": {"new": "RM06ID70", "obj": "MM_EINA"},
}

# Very old archiving (*30) -> generic advice to move to *70
ARCHIVE_30_PREFIXES = ["RM06E", "RM06B", "RM06I"]  # EKKO/EBAN/EINA families
# Read programs: still usable, but recommend SARI
READ_REPORTS = {"RM06ER30", "RM06BR30", "RM06IR30"}

# ------------------------------------------------------------
# Regexes
# ------------------------------------------------------------

# CALL TRANSACTION / SUBMIT for transactions
TXN_NAMES = sorted(TXN_MAP.keys(), key=len, reverse=True)
TXN_RE = re.compile(
    rf"""
    (?P<full>
        (?P<stmt>CALL\s+TRANSACTION|SUBMIT)
        \s+
        ['"]?(?P<name>{'|'.join(map(re.escape, TXN_NAMES))})['"]?
        \s*\.?
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

# CALL FUNCTION for BAPIs/IDoc FMs
FUNC_NAMES = sorted(set(BAPI_MAP.keys()) | set(IDOC_MAP.keys()), key=len, reverse=True)
if FUNC_NAMES:
    FUNC_RE = re.compile(
        rf"""
        (?P<full>
            CALL\s+FUNCTION
            \s+
            ['"](?P<name>{'|'.join(map(re.escape, FUNC_NAMES))})['"]
            [^\.]*\.
        )
        """,
        re.IGNORECASE | re.VERBOSE | re.DOTALL,
    )
else:
    FUNC_RE = None

# SUBMIT for archiving reports (*47 -> *70)
ARCH47_NAMES = sorted(ARCHIVE_REPORT_MAP.keys(), key=len, reverse=True)
ARCH47_RE = re.compile(
    rf"""
    (?P<full>
        (?P<stmt>SUBMIT)
        \s+
        (?P<name>{'|'.join(map(re.escape, ARCH47_NAMES))})
        \b
        [^\.]*\.
    )
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

# SUBMIT for *30 family (very old)
ARCH30_RE = re.compile(
    rf"""
    (?P<full>
        (?P<stmt>SUBMIT)
        \s+
        (?P<name>(?:{'|'.join(map(re.escape, ARCHIVE_30_PREFIXES))})[A-Z]*30)
        \b
        [^\.]*\.
    )
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

# SUBMIT read-programs (still usable; recommend SARI)
READ_RE = re.compile(
    rf"""
    (?P<full>
        (?P<stmt>SUBMIT)
        \s+
        (?P<name>{'|'.join(map(re.escape, READ_REPORTS))})
        \b
        [^\.]*\.
    )
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

# ------------------------------------------------------------
# Models – Reference A style
# ------------------------------------------------------------

class Finding(BaseModel):
    prog_name: Optional[str] = None
    incl_name: Optional[str] = None
    types: Optional[str] = None
    blockname: Optional[str] = None
    starting_line: Optional[int] = None
    ending_line: Optional[int] = None
    issues_type: Optional[str] = None      # e.g. MM_PUR_Transaction / MM_PUR_BAPI / MM_PUR_ArchiveReport47 / ...
    severity: Optional[str] = None         # always "error"
    message: Optional[str] = None
    suggestion: Optional[str] = None
    snippet: Optional[str] = None          # single affected line only


class Unit(BaseModel):
    pgm_name: str
    inc_name: str
    type: str
    name: Optional[str] = None
    class_implementation: Optional[str] = None
    code: Optional[str] = ""
    findings: Optional[List[Finding]] = None


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def get_line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def extract_line(text: str, pos: int) -> str:
    s = text.rfind("\n", 0, pos) + 1
    e = text.find("\n", pos)
    if e == -1:
        e = len(text)
    return text[s:e].strip()


def _mk_suggested_statement(kind: str, old: str, news: List[str], stmt: str) -> str:
    up = stmt.upper()
    if kind == "txn":
        if len(news) == 1:
            if up.startswith("SUBMIT"):
                return f"SUBMIT {news[0]}."
            else:
                return f"CALL TRANSACTION '{news[0]}'."
        else:
            if up.startswith("SUBMIT"):
                return " or ".join([f"SUBMIT {n}." for n in news])
            else:
                return " or ".join([f"CALL TRANSACTION '{n}'." for n in news])
    if kind == "func":
        return f"CALL FUNCTION '{news[0]}'."
    if kind == "report":
        return f"SUBMIT {news[0]}."
    return ""


# ------------------------------------------------------------
# Core scanner
# ------------------------------------------------------------

def scan_unit(unit: Unit) -> Unit:
    src = unit.code or ""
    findings: List[Finding] = []

    # 1) Transactions
    for m in TXN_RE.finditer(src):
        stmt = m.group("stmt")
        name = m.group("name").upper()
        repls = TXN_MAP.get(name, [])
        if not repls:
            continue

        suggested = _mk_suggested_statement("txn", name, repls, stmt)
        note = None
        if name == "ME25":
            note = "ME25 functions available via ME21N (use Hold / Enjoy features)."
        elif name == "ME27":
            note = "PO without material: create via ME21N."

        msg = f"Obsolete MM Purchasing transaction '{name}' used."
        if note:
            msg = msg + " " + note

        line_no = get_line(src, m.start())
        line_txt = extract_line(src, m.start())

        findings.append(
            Finding(
                prog_name=unit.pgm_name,
                incl_name=unit.inc_name,
                types=unit.type,
                blockname=unit.name,
                starting_line=line_no,
                ending_line=line_no,
                issues_type="MM_PUR_Transaction",
                severity="error",
                message=msg,
                suggestion=suggested,
                snippet=line_txt,
            )
        )

    # 2) BAPIs & IDoc input FMs
    if FUNC_RE:
        for m in FUNC_RE.finditer(src):
            name = m.group("name").upper()
            stmt = "CALL FUNCTION"
            issues_type = None
            msg = ""
            suggested = ""
            note = None

            if name in BAPI_MAP:
                info = BAPI_MAP[name]
                new = info["new"]
                note = info.get("note")
                issues_type = "MM_PUR_BAPI"
                msg = f"Obsolete MM Purchasing BAPI '{name}' used."
                suggested = _mk_suggested_statement("func", name, [new], stmt)
            elif name in IDOC_MAP:
                info = IDOC_MAP[name]
                new = info["new"]
                note = info.get("note")
                issues_type = "MM_PUR_IDocFunction"
                msg = f"Obsolete MM Purchasing IDoc FM '{name}' used."
                suggested = _mk_suggested_statement("func", name, [new], stmt)

            if not issues_type:
                continue

            if note:
                msg = msg + " " + note

            line_no = get_line(src, m.start())
            line_txt = extract_line(src, m.start())

            findings.append(
                Finding(
                    prog_name=unit.pgm_name,
                    incl_name=unit.inc_name,
                    types=unit.type,
                    blockname=unit.name,
                    starting_line=line_no,
                    ending_line=line_no,
                    issues_type=issues_type,
                    severity="error",
                    message=msg,
                    suggestion=suggested,
                    snippet=line_txt,
                )
            )

    # 3) Archiving reports *47 -> *70
    for m in ARCH47_RE.finditer(src):
        name = m.group("name").upper()
        info = ARCHIVE_REPORT_MAP.get(name)
        if not info:
            continue
        new = info["new"]
        obj = info["obj"]
        suggested = _mk_suggested_statement("report", name, [new], "SUBMIT")
        msg = (
            f"Obsolete archiving report '{name}' for object {obj} used. "
            f"Use '{new}' (EhP4+ *70 version)."
        )

        line_no = get_line(src, m.start())
        line_txt = extract_line(src, m.start())

        findings.append(
            Finding(
                prog_name=unit.pgm_name,
                incl_name=unit.inc_name,
                types=unit.type,
                blockname=unit.name,
                starting_line=line_no,
                ending_line=line_no,
                issues_type="MM_PUR_ArchiveReport47",
                severity="error",
                message=msg,
                suggestion=suggested,
                snippet=line_txt,
            )
        )

    # 4) Very old *30 archiving reports
    for m in ARCH30_RE.finditer(src):
        name = m.group("name").upper()
        suggested = "SUBMIT <corresponding RM06**70 report>."
        msg = (
            f"Very old archiving report '{name}' used. "
            f"Move to RM06**70 family reports (EhP4+)."
        )

        line_no = get_line(src, m.start())
        line_txt = extract_line(src, m.start())

        findings.append(
            Finding(
                prog_name=unit.pgm_name,
                incl_name=unit.inc_name,
                types=unit.type,
                blockname=unit.name,
                starting_line=line_no,
                ending_line=line_no,
                issues_type="MM_PUR_ArchiveReport30",
                severity="error",
                message=msg,
                suggestion=suggested,
                snippet=line_txt,
            )
        )

    # 5) Read programs (still usable) – recommend SARI
    for m in READ_RE.finditer(src):
        name = m.group("name").upper()
        suggested = "Use transaction SARI (Archive Information System) to display archived MM documents."
        msg = (
            f"Archive read program '{name}' used. Program is still usable, "
            f"but Archive Information System (SARI) is recommended."
        )

        line_no = get_line(src, m.start())
        line_txt = extract_line(src, m.start())

        findings.append(
            Finding(
                prog_name=unit.pgm_name,
                incl_name=unit.inc_name,
                types=unit.type,
                blockname=unit.name,
                starting_line=line_no,
                ending_line=line_no,
                issues_type="MM_PUR_ArchiveReadReport",
                severity="error",
                message=msg,
                suggestion=suggested,
                snippet=line_txt,
            )
        )

    out = Unit(**unit.model_dump())
    out.findings = findings if findings else None
    return out


# ------------------------------------------------------------
# Endpoints – always two
# ------------------------------------------------------------

@app.post("/remediate-array", response_model=List[Unit])
async def remediate_mm_purchasing_array(units: List[Unit] = Body(...)):
    """
    Scan an array of units; return only those with findings (positive only).
    """
    results: List[Unit] = []
    for u in units:
        res = scan_unit(u)
        if res.findings:
            results.append(res)
    return results


@app.post("/remediate", response_model=Unit)
async def remediate_mm_purchasing_single(unit: Unit = Body(...)):
    """
    Scan a single unit; always return the unit with any findings attached.
    """
    return scan_unit(unit)
