"""Policy-curated aliases and two-stage compositions with exact schema checks."""

from services.contracts import check
from services.workers.sample import schema

EQUIVALENTS = {"factory.normalize": "sample.normalize-text"}
COMPOSITIONS = {
    "factory.text-analysis": ("text", "analysis", (("sample.extractor", "text", "text", {}),
                                                 ("sample.analyzer", "empty", "analysis", {"source": schema("text")}))),
}


def pick(catalog, capability, input_schema, output_schema, dependencies, version=None):
    for manifest in catalog:
        if (manifest["capability"], manifest["input_schema"], manifest["output_schema"], manifest["dependencies"]) == (
            capability, input_schema, output_schema, dependencies
        ) and (version is None or manifest["service_version"] == version):
            return manifest
    return None


def resolve(catalog, request):
    check("factory-resolution", request)
    ident = request["capability_id"]
    match = pick(catalog, ident, request["input_schema"], request["output_schema"],
                 request["dependencies"], request.get("service_version"))
    if match:
        return "exact", [match]
    if "service_version" in request:
        # An explicit version cannot be replaced by an alias or plan.
        return "missing", []
    if ident in EQUIVALENTS:
        match = pick(catalog, EQUIVALENTS[ident], request["input_schema"], request["output_schema"], request["dependencies"])
        if match:
            return "equivalent", [match]
    plan = COMPOSITIONS.get(ident)
    if plan and not request["dependencies"] and (request["input_schema"], request["output_schema"]) == tuple(map(schema, plan[:2])):
        stages = [pick(catalog, capability, schema(source), schema(target), deps)
                  for capability, source, target, deps in plan[2]]
        if all(stages):
            return "composition", stages
    return "missing", []
