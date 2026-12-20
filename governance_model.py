"""Finite release-record policy; no authorization or proof of test execution."""
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import re
from pathlib import Path

REQUIRED=("description-validation","provider-verification","consumer-compatibility",
          "security-review","operational-readiness")
DIGEST=re.compile(r"[0-9a-f]{64}")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def pointer(parts):
    return "/" + "/".join(p.replace("~","~0").replace("/","~1") for p in parts) if parts else ""

@dataclass(frozen=True)
class Change:
    path:str
    kind:str
    level:str

def classify(parts,kind):
    # Conservative review of all changed paths, except the exact revision label.
    if parts==("info","version") and kind=="replace":return "metadata"
    if kind=="remove" and parts and parts[0]=="paths":
        if len(parts)<=3 or (len(parts)==5 and parts[3]=="responses"):
            return "blocking"
    return "review"

def changes(old,new,parts=()):
    """JSON structural scan; not a semantic OpenAPI compatibility proof."""
    if isinstance(old,dict) and isinstance(new,dict):
        result=[]
        for k in sorted(old.keys()|new.keys()):
            here=parts+(k,)
            if k not in old:result.append(Change(pointer(here),"add",classify(here,"add")))
            elif k not in new:result.append(Change(pointer(here),"remove",classify(here,"remove")))
            else:result.extend(changes(old[k],new[k],here))
        return result
    # JSON encoding distinguishes true from 1; lists treated atomically.
    if json.dumps(old,sort_keys=True)!=json.dumps(new,sort_keys=True):
        return [Change(pointer(parts),"replace",classify(parts,"replace"))]
    return []

@dataclass(frozen=True)
class Evidence:
    gate:str
    status:str
    contract_sha:str
    build_sha:str
    artifact_sha:str

@dataclass(frozen=True)
class ExceptionRecord:
    path:str
    kind:str
    contract_sha:str
    baseline_sha:str
    build_sha:str
    owner:str
    rationale:str
    expires:date

def review(old_bytes,new_bytes,build_sha,evidence,artifacts,exceptions,as_of):
    """Deterministic policy evaluator over supplied records and actual bytes.
    Trust/authentication of records and approval actors is outside this model.
    """
    if not DIGEST.fullmatch(build_sha):raise ValueError("invalid build digest")
    baseline=sha(old_bytes);candidate=sha(new_bytes)
    diff=changes(json.loads(old_bytes),json.loads(new_bytes))
    reasons=[]
    for gate in REQUIRED:
        rows=[e for e in evidence if e.gate==gate]
        if len(rows)!=1:
            reasons.append(gate+":missing-or-duplicate");continue
        e=rows[0]
        if e.contract_sha!=candidate or e.build_sha!=build_sha:
            reasons.append(gate+":stale");continue
        if e.status!="PASS":
            reasons.append(gate+":not-pass");continue
        if (not DIGEST.fullmatch(e.artifact_sha) or
            gate not in artifacts or sha(artifacts[gate])!=e.artifact_sha or not artifacts[gate]):
            reasons.append(gate+":artifact-mismatch")
    for c in diff:
        if c.level=="blocking":
            reasons.append("blocking-change:"+c.path)
        elif c.level=="review":
            matching=[x for x in exceptions if x.path==c.path and x.kind==c.kind and
                      x.contract_sha==candidate and x.baseline_sha==baseline and
                      x.build_sha==build_sha and x.owner.strip() and x.rationale.strip() and
                      x.expires>=as_of]
            if len(matching)!=1:reasons.append("change-review:"+c.path)
    return {"decision":"BLOCKED" if reasons else "ELIGIBLE",
            "reasons":reasons,"baseline_sha":baseline,"candidate_sha":candidate,
            "changes":[vars(c) for c in diff]}

def local_record(root):
    """Actual current teaching artifacts; missing gates explicitly OPEN."""
    root=Path(root)
    source=(root/"toolkit/openapi_registry.json").read_bytes()
    # Digest a deterministic inventory of toolkit file content, not a deployable binary.
    inventory={str(p.relative_to(root/"toolkit")):sha(p.read_bytes())
               for p in sorted((root/"toolkit").rglob("*")) if p.is_file() and
               "__pycache__" not in p.parts}
    build=sha(json.dumps(inventory,sort_keys=True).encode())
    # Prior chapter logs are not a complete release-grade verification suite.
    records=[Evidence(g,"OPEN",sha(source),build,"") for g in REQUIRED]
    result=review(source,source,build,records,{},[],date(2026,12,20))
    return {"scope":"educational project; no release-grade attestation",
            "build_inventory":inventory,"build_sha":build,"as_of":"2026-12-20",
            "record":[vars(r) for r in records],"review":result}
