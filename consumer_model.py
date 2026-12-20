"""Limited consumer and documented-example checks; local fixtures only."""
from dataclasses import dataclass
import http.client
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator
from contract_model import check_profile,schema_for,valid_input,verify_response,MEDIA
from problem_model import strict_decode

DOCUMENT=Path(__file__).with_name("openapi_registry_documented.json")
ID=re.compile(r"[a-z][a-z0-9-]{0,31}")
LOCATION=re.compile(r"/observations/([a-z][a-z0-9-]{0,31})")


class ContractError(Exception):
    pass


class TransportFailure(Exception):
    """A request failed; a write's outcome is not inferred from this exception."""


def load_document():
    doc=json.loads(DOCUMENT.read_text(encoding="utf-8"))
    check_examples(doc)
    return doc


def check_examples(doc):
    """All example-bearing content of the restricted two-operation artifact."""
    check_profile(doc)
    count=0
    def content_examples(content):
        schemas=schema_for(doc,content)
        examples=content[MEDIA].get("examples")
        if not isinstance(examples,dict) or not examples:
            raise ContractError("missing named examples")
        for ex in examples.values():
            if "value" not in ex or "externalValue" in ex or "$ref" in ex:
                raise ContractError("unsupported example")
            if not Draft202012Validator(schemas).is_valid(ex["value"]):
                raise ContractError("example fails schema")
        return len(examples)
    for item in doc["paths"].values():
        for op in item.values():
            for p in op.get("parameters",[]):
                if "example" not in p or not Draft202012Validator(p["schema"]).is_valid(p["example"]):
                    raise ContractError("parameter example")
                count+=1
            if "requestBody" in op:
                count+=content_examples(op["requestBody"]["content"])
            for res in op["responses"].values():
                count+=content_examples(res["content"])
                for rule in res.get("headers",{}).values():
                    if "example" not in rule or not Draft202012Validator(rule["schema"]).is_valid(rule["example"]):
                        raise ContractError("header example")
                    count+=1
    return count


@dataclass(frozen=True)
class Result:
    status:int
    headers:dict
    body:dict


class Client:
    """No external URLs, redirects, automatic retries, or live credentials."""
    def __init__(self,port,doc,*,limit=8192):
        if type(port) is not int or not 1<=port<=65535:raise ValueError("invalid port")
        self.port=port
        self.doc=doc
        self.limit=limit

    def exchange(self,method,path,template,body=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=2)
        try:
            headers={"Accept":MEDIA}
            if body is not None:headers["Content-Type"]=MEDIA
            payload=json.dumps(body,allow_nan=False).encode() if body is not None else None
            conn.request(method,path,body=payload,headers=headers)
            response=conn.getresponse()
            fields={}
            for name,value in response.getheaders():
                key=name.lower()
                if key in fields:raise ContractError("duplicate response header outside profile")
                fields[key]=value
            length=fields.get("content-length","")
            if (fields.get("transfer-encoding") is not None or
                not re.fullmatch(r"[0-9]{1,8}",length) or int(length)>self.limit):
                raise ContractError("unsupported response framing or size")
            raw=response.read(self.limit+1)
            if len(raw)!=int(length):raise ContractError("response length mismatch")
            try:instance=strict_decode(raw)
            except (ValueError,RecursionError) as e:raise ContractError("invalid response JSON") from e
            if not verify_response(self.doc,method,template,response.status,fields,instance):
                raise ContractError("response outside documented contract")
            return Result(response.status,fields,instance)
        except (OSError,http.client.HTTPException) as e:
            raise TransportFailure("exchange failed; operation outcome not established") from e
        finally:conn.close()

    def get(self,ident):
        if not isinstance(ident,str) or not ID.fullmatch(ident):raise ValueError("invalid identifier")
        result=self.exchange("GET","/observations/"+ident,"/observations/{id}")
        if result.status==200 and result.body["id"]!=ident:
            raise ContractError("retrieval returned different identity")
        return result

    def create(self,body):
        if not valid_input(self.doc,body):raise ValueError("request outside schema")
        result=self.exchange("POST","/observations","/observations",body)
        if result.status==201:
            loc=LOCATION.fullmatch(result.headers["location"])
            if not loc or loc[1]!=result.body["id"] or loc[1]!=body["id"]:
                raise ContractError("creation identity mismatch")
        return result

    def create_and_read(self,body):
        result=self.create(body)
        if result.status!=201:return result,None
        follow=self.get(LOCATION.fullmatch(result.headers["location"])[1])
        if follow.status!=200 or follow.body!=result.body:
            raise ContractError("created resource not confirmed")
        return result,follow
