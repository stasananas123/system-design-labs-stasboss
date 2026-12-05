"""Checks every example in openapi.yaml against its schema (jsonschema, draft 2020-12)."""
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

doc = yaml.safe_load(open("openapi.yaml"))
reg = Registry().with_resource("urn:doc", Resource.from_contents({**doc, "$schema": "https://json-schema.org/draft/2020-12/schema"}))
n = bad = 0
for path, ops in doc["paths"].items():
    for method, op in ops.items():
        for status, r in op["responses"].items():
            c = r.get("content", {}).get("application/json")
            if not c:
                continue
            ref = c["schema"]["$ref"].replace("#/", "urn:doc#/")
            v = Draft202012Validator({"$ref": ref}, registry=reg)
            for name, e in c["examples"].items():
                n += 1
                errs = list(v.iter_errors(e["value"]))
                if errs:
                    bad += 1
                    print("FAIL", method.upper(), path, status, name, errs[0].message)
print(f"{n} examples checked, {bad} invalid")
