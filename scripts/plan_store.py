"""Store immutable, revisioned plan packages in an isolated SQLite database."""

import json
import sqlite3
from collections import Counter
from pathlib import Path


DETAILS = ("start", "command", "dispatch", "termination")
SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS skill_plan_version (
        version_id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision > 0),
        schema_version INTEGER NOT NULL CHECK (schema_version = 1),
        hazard TEXT NOT NULL,
        source_sha256 TEXT NOT NULL CHECK (length(source_sha256) = 64),
        source_status TEXT NOT NULL CHECK (source_status IN ('pending', 'conflict', 'verified')),
        enabled INTEGER NOT NULL CHECK (enabled = 0),
        package_json TEXT NOT NULL,
        PRIMARY KEY (version_id, revision)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS skill_plan_record (
        version_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        category TEXT NOT NULL CHECK (category IN (
            'field', 'level', 'criterion', 'start', 'command', 'dispatch', 'termination',
            'group', 'step', 'member_duty'
        )),
        response_level INTEGER NOT NULL CHECK (response_level >= 0),
        record_id TEXT NOT NULL CHECK (length(record_id) > 0),
        sort_no INTEGER NOT NULL CHECK (sort_no > 0),
        record_json TEXT NOT NULL,
        PRIMARY KEY (version_id, revision, category, response_level, record_id),
        UNIQUE (version_id, revision, category, response_level, sort_no),
        FOREIGN KEY (version_id, revision) REFERENCES skill_plan_version(version_id, revision)
    )
    """,
    """
    CREATE VIEW IF NOT EXISTS skill_plan_versions AS
    SELECT version_id, revision, schema_version, hazard, source_sha256, source_status, enabled
    FROM skill_plan_version
    """,
)
PROJECTIONS = {
    "fields": ("field",),
    "response_levels": ("level",),
    "response_criteria": ("criterion",),
    "response_details": DETAILS,
    "groups": ("group",),
    "steps": ("step",),
    "member_duties": ("member_duty",),
}
INSERT_VERSION = """
    INSERT INTO skill_plan_version
        (version_id, revision, schema_version, hazard, source_sha256, source_status, enabled, package_json)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (version_id, revision) DO NOTHING
"""
INSERT_RECORD = """
    INSERT INTO skill_plan_record
        (version_id, revision, category, response_level, record_id, sort_no, record_json)
    VALUES (?, ?, ?, ?, ?, ?, ?)
"""


def connect(path, writable=True):
    """Open a SQLite connection with foreign-key enforcement enabled."""
    database = path if writable else Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(database, uri=not writable)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def version_values(package):
    source = package["source"]
    return (
        package["version_id"], package["revision"], package["schema_version"], package["hazard"],
        source["sha256"], source["source_status"], int(source["enabled"]),
    )


def records(package):
    for position, field in enumerate(package["fields"], 1):
        yield "field", 0, field["id"], position, field
    for position, level in enumerate(package["levels"], 1):
        number = level["level"]
        yield "level", number, str(number), position, {key: level[key] for key in ("level", "name", "match")}
        for sort_no, criterion in enumerate(level["criteria"], 1):
            yield "criterion", number, criterion["id"], sort_no, criterion
        for name in DETAILS:
            yield name, number, name, 1, level["details"][name]
    for key, category in (("groups", "group"), ("steps", "step"), ("member_duties", "member_duty")):
        for position, record in enumerate(package[key], 1):
            yield category, 0, record["id"], position, record


def expected_records(package):
    return {(category, level, key, order, canonical(value))
            for category, level, key, order, value in records(package)}


def stored_records(conn, version_id, revision):
    return {
        tuple(row) for row in conn.execute("""
            SELECT category, response_level, record_id, sort_no, record_json
            FROM skill_plan_record WHERE version_id = ? AND revision = ?
        """, (version_id, revision))
    }


def source_records(package):
    return [
        (category, level, order, value["source"] if category in ("criterion", "group", "step", "member_duty") else value)
        for category, level, _, order, value in records(package)
        if category not in ("field", "level")
    ]


def initialize(conn):
    for statement in SCHEMA:
        conn.execute(statement)
    for name, categories in PROJECTIONS.items():
        category_literals = ", ".join(f"'{category}'" for category in categories)
        conn.execute(f"""
            CREATE VIEW IF NOT EXISTS skill_plan_{name} AS
            SELECT version_id, revision, category, NULLIF(response_level, 0) AS response_level,
                   record_id, sort_no, record_json
            FROM skill_plan_record WHERE category IN ({category_literals})
        """)


def save(conn, package):
    """Validate and write a draft, preserving any transaction the caller already opened."""
    from business_plan import validate_package

    validate_package(package)
    source = package["source"]
    key = package["version_id"], package["revision"]
    body = canonical(package)
    version = (*version_values(package), body)
    nested = conn.in_transaction
    if nested:
        start, finish, undo = (
            "SAVEPOINT aba_skill_plan_save", "RELEASE SAVEPOINT aba_skill_plan_save", "ROLLBACK TO SAVEPOINT aba_skill_plan_save",
        )
    else:
        # Acquire the writer lock before schema reads or inserts on an existing database.
        start, finish, undo = "BEGIN IMMEDIATE", "COMMIT", "ROLLBACK"
    conn.execute(start)
    try:
        initialize(conn)
        previous_source = conn.execute("""
            SELECT hazard, source_sha256 FROM skill_plan_version WHERE version_id = ? LIMIT 1
        """, (key[0],)).fetchone()
        if previous_source is not None and tuple(previous_source) != (package["hazard"], source["sha256"]):
            raise ValueError(f"预案版本 {key[0]} 已绑定其他灾种或原件指纹。请使用新的 version_id。")
        earlier = (json.loads(row[0]) for row in conn.execute(
            "SELECT package_json FROM skill_plan_version WHERE version_id = ?", (key[0],)
        ))
        inventory = source_records(package)
        if any(source_records(candidate) != inventory for candidate in earlier
               if candidate.get("extraction_sha256") == package["extraction_sha256"]):
            raise ValueError(f"预案版本 {key[0]} 在相同拆解指纹下改动了原条款清单。请用拆解稿重新编译。")
        inserted = conn.execute(INSERT_VERSION, version).rowcount == 1
        if inserted:
            conn.executemany(INSERT_RECORD, (
                (*key, category, level, record_id, position, canonical(record))
                for category, level, record_id, position, record in records(package)
            ))
        else:
            existing = conn.execute("""
                SELECT package_json FROM skill_plan_version WHERE version_id = ? AND revision = ?
            """, key).fetchone()
            if existing[0] != body:
                raise ValueError(f"预案版本 {key[0]} 的修订 {key[1]} 已保存不同内容。请指定新的 revision。")
            load(conn, *key)
            if stored_records(conn, *key) != expected_records(package):
                raise ValueError(f"预案版本 {key[0]} 的修订 {key[1]} 条目表与业务包不一致。请先运行 audit。")
        conn.execute(finish)
    except BaseException:
        conn.execute(undo)
        if nested:
            conn.execute(finish)
        raise
    return "saved" if inserted else "unchanged"


def load(conn, version_id, revision=None):
    """Read an exact revision or the highest saved revision for a version ID."""
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_plan_version'").fetchone()
    row = None
    if exists:
        columns = "version_id, revision, schema_version, hazard, source_sha256, source_status, enabled, package_json"
        if revision is None:
            row = conn.execute(f"""
                SELECT {columns} FROM skill_plan_version WHERE version_id = ? ORDER BY revision DESC LIMIT 1
            """, (version_id,)).fetchone()
        else:
            row = conn.execute(f"""
                SELECT {columns} FROM skill_plan_version WHERE version_id = ? AND revision = ?
            """, (version_id, revision)).fetchone()
    if row is None:
        label = version_id if revision is None else f"{version_id} 修订 {revision}"
        raise KeyError(f"本地计划库未找到 {label}。")
    from business_plan import validate_package

    package = json.loads(row[-1])
    validate_package(package)
    if tuple(row[:-1]) != version_values(package):
        raise ValueError(f"数据库版本列与业务包不一致：{version_id} 修订 {row[1]}")
    return package


def audit(conn):
    """Read one database snapshot and compare package contents with all SQL projections."""
    findings = []
    plans = []
    conn.execute("SAVEPOINT aba_skill_plan_audit")
    try:
        integrity = [row[0] for row in conn.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            findings.extend(integrity)
        findings.extend(f"外键异常：{tuple(row)}" for row in conn.execute("PRAGMA foreign_key_check"))
        versions = [tuple(row) for row in conn.execute(
            "SELECT version_id, revision FROM skill_plan_version ORDER BY version_id, revision"
        )]
        if not versions:
            findings.append("库内没有预案版本")
        visible = [tuple(row) for row in conn.execute(
            "SELECT * FROM skill_plan_versions ORDER BY version_id, revision"
        )]
        for view in PROJECTIONS:
            ghost = conn.execute(f"""
                SELECT 1 FROM skill_plan_{view} AS v
                WHERE NOT EXISTS (
                    SELECT 1 FROM skill_plan_version AS p
                    WHERE p.version_id = v.version_id AND p.revision = v.revision
                ) LIMIT 1
            """).fetchone()
            if ghost:
                findings.append(f"查询视图 skill_plan_{view} 含未登记版本")
        visible_expected = []
        inventories = {}
        for version_id, revision in versions:
            label = f"{version_id} 修订 {revision}"
            try:
                package = load(conn, version_id, revision)
            except (ValueError, KeyError) as exc:
                findings.append(f"{label} {exc}")
                continue
            visible_expected.append(version_values(package))
            inventory_key = (version_id, package["extraction_sha256"])
            inventory = source_records(package)
            if inventories.setdefault(inventory_key, inventory) != inventory:
                findings.append(f"{label} 相同拆解指纹的原条款清单不一致")
            expected = expected_records(package)
            actual = stored_records(conn, version_id, revision)
            if actual != expected:
                findings.append(f"{label} 条目表与业务包不一致，缺失或改动 {len(expected - actual)} 条，额外或改动 {len(actual - expected)} 条")
            for view in PROJECTIONS:
                exported = [
                    (row[0], row[1] or 0, row[2], row[3], row[4]) for row in conn.execute(f"""
                        SELECT category, response_level, record_id, sort_no, record_json
                        FROM skill_plan_{view} WHERE version_id = ? AND revision = ?
                    """, (version_id, revision))
                ]
                logical = {item for item in expected if item[0] in PROJECTIONS[view]}
                if len(exported) != len(logical) or set(exported) != logical:
                    findings.append(f"{label} 查询视图 skill_plan_{view} 与业务包不一致")
            plans.append({
                "version_id": version_id, "revision": revision, "hazard": package["hazard"],
                "source_status": package["source"]["source_status"], "enabled": package["source"]["enabled"],
                "counts": dict(sorted(Counter(item[0] for item in expected).items())),
            })
        if visible != visible_expected:
            findings.append("查询视图 skill_plan_versions 与业务包不一致")
    finally:
        conn.execute("RELEASE SAVEPOINT aba_skill_plan_audit")
    return {"status": "FAIL" if findings else "PASS", "plans": plans, "findings": findings}
