"""Check source-declared identity, localization and reaction roles."""
from collections import defaultdict

# Molecular identities, cell structures, and process nodes used by type-specific checks.
ALIASES = {
    "gene": ("基因",), "protein": ("蛋白", "蛋白质", "转录因子", "transcription factor",
                                    "受体", "receptor", "protein kinase", "蛋白激酶"),
    "complex": ("复合物", "protein complex"), "family": ("家族", "protein family"),
    "process": ("过程", "反应", "reaction"), "rna": ("核糖核酸",),
    "mirna": ("microrna", "micro-rna", "微小rna"),
    "lncrna": ("long noncoding rna", "long non-coding rna", "长链非编码rna"),
    "mrna": ("messenger rna", "信使rna"), "dna": ("脱氧核糖核酸",),
    "metabolite": ("代谢物",), "ion": ("离子",), "small molecule": ("小分子",),
    "cell": ("细胞",), "compartment": ("区室", "细胞区室"),
}
KINDS = {label: kind for kind, aliases in ALIASES.items() for label in (kind, *aliases)}
ROLES = {"ligand", "配体", "enzyme", "酶", "kinase", "激酶", "ion channel", "离子通道", "signal", "信号"}


def check(nodes, edges, regions):
    warnings = []
    aliases = defaultdict(list)
    types = {}
    identities = {}
    for key, node in nodes.items():
        raw = node.get("entity_type")
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"{key}: supply a nonempty entity_type")
        name = " ".join(raw.casefold().split())
        kind = KINDS.get(name)
        if kind is None:
            reason = "functional role only" if name in ROLES else "unrecognized entity type"
            warnings.append(f"{key}: {raw!r} ({reason}); verify molecular identity before applying "
                            "gene-symbol and modification-target checks")
        node["normalized_type"] = kind
        types[key] = kind or name
        identity = node.get("canonical_id")
        if identity:
            identity_key = (node.get("species"), identity)
            previous = identities.setdefault(identity_key, (key, types[key]))
            if previous[1] != types[key]:
                warnings.append(f"{key} and {previous[0]}: one canonical identifier used for distinct entity types")
        if types[key] == "gene" and node.get("official_symbol") and node["label"] != node["official_symbol"]:
            warnings.append(f"{key}: displayed gene label differs from source-declared official_symbol; verify alias or formatting")
        allowed = node.get("allowed_regions")
        place = node.get("parent") or node.get("membrane")
        if allowed is not None and (not isinstance(allowed, list) or any(r not in regions for r in allowed)):
            raise ValueError(f"{key}: allowed_regions must list declared region IDs")
        if allowed is not None and place not in allowed:
            raise ValueError(f"{key}: location contradicts the source-declared allowed_regions")
        spellings = node.get("aliases", [])
        if not isinstance(spellings, list):
            raise ValueError(f"{key}: aliases must be a list")
        for label in {node["label"], *spellings}:
            aliases[(node.get("species"), label.casefold())].append(key)
        if node.get("members"):
            if types[key] not in {"complex", "family"} or any(
                    m == key or m not in nodes for m in node["members"]):
                raise ValueError(f"{key}: verify complex/family member IDs")
        if types[key] == "process":
            node.setdefault("radius", 0)
    for (_, label), keys in aliases.items():
        if len({types[key] for key in keys}) > 1:
            warnings.append(f"{label}: shared display name or alias across types {keys}; verify identity against source")
    roles = defaultdict(set)
    for edge in edges:
        src, dst, relation = edge["from"], edge["to"], edge["relation"]
        a, b = nodes[src], nodes[dst]
        if relation in {"phosphorylate", "ubiquitinate"} and types[dst] == "gene":
            warnings.append(f"{edge['id']}: target is labelled as a gene; verify whether the source refers to a gene product")
        if relation == "transport":
            if src == dst:
                raise ValueError(f"{edge['id']}: transport needs two location-specific instances")
            for field in ("canonical_id", "species"):
                if a.get(field) and b.get(field) and a[field] != b[field]:
                    raise ValueError(f"{edge['id']}: transport {field} conflicts")
            pa, pb = (n.get("parent") or n.get("membrane") for n in (a, b))
            if pa and pa == pb:
                warnings.append(f"{edge['id']}: transport endpoints share a drawn compartment; verify sublocations")
            if not (pa and pb and a.get("canonical_id") and b.get("canonical_id")):
                warnings.append(f"{edge['id']}: transport identity or location requires source review")
        if relation in {"substrate", "catalyze", "product"}:
            process = src if relation == "product" else dst
            if types[process] != "process":
                raise ValueError(f"{edge['id']}: {relation} points in the wrong direction or lacks a process node")
            roles[process].add(relation)
    for key in nodes:
        if types[key] == "process" and not {"substrate","product"} <= roles[key]:
            warnings.append(f"{key}: reaction has an unspecified input or output; check source scope")
    return warnings
