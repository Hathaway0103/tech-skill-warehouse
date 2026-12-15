"""Check source-declared identity, localization and reaction roles."""

from collections import defaultdict

# Molecular identities, cell structures, and process nodes used by type-specific checks.
ALIASES = {
    "gene": ("基因",),
    "protein": (
        "蛋白",
        "蛋白质",
        "转录因子",
        "transcription factor",
        "受体",
        "receptor",
        "protein kinase",
        "蛋白激酶",
    ),
    "complex": ("复合物", "protein complex"),
    "family": ("家族", "protein family"),
    "process": ("过程", "反应", "reaction"),
    "rna": ("核糖核酸",),
    "mirna": ("microrna", "micro-rna", "微小rna"),
    "lncrna": ("long noncoding rna", "long non-coding rna", "长链非编码rna"),
    "mrna": ("messenger rna", "信使rna"),
    "dna": ("脱氧核糖核酸",),
    "metabolite": ("代谢物",),
    "ion": ("离子",),
    "small molecule": ("小分子",),
    "cell": ("细胞",),
    "compartment": ("区室", "细胞区室"),
}
ALIASES["protein"] += (
    "kinase",
    "激酶",
    "phosphatase",
    "磷酸酶",
    "ligase",
    "连接酶",
    "gef",
    "gap",
    "gtpase",
    "protease",
    "蛋白酶",
    "transporter",
    "转运蛋白",
    "ion channel",
    "离子通道",
    "cytokine",
    "细胞因子",
    "growth factor",
    "生长因子",
    "adaptor",
    "接头蛋白",
    "scaffold",
    "支架蛋白",
    "transmembrane receptor",
    "跨膜受体",
    "rtk",
    "gpcr",
    "enzyme",
    "酶",
    "peptide hormone",
    "肽类激素",
    "receptor tyrosine kinase",
    "受体酪氨酸激酶",
    "g protein-coupled receptor",
    "g蛋白偶联受体",
)
ALIASES.update(
    {
        "trna": ("transfer rna", "转运rna"),
        "rrna": ("ribosomal rna", "核糖体rna"),
        "chromatin": ("染色质",),
        "second messenger": ("第二信使",),
        "organelle": ("细胞器",),
        "membrane": ("膜", "细胞膜"),
        "phenotype": ("表型",),
        "lipid": ("脂质",),
        "peptide": ("肽", "多肽"),
    }
)
KINDS = {label: kind for kind, aliases in ALIASES.items() for label in (kind, *aliases)}
ROLES = {"ligand", "配体", "signal", "信号", "hormone", "激素"}
REGION_NAMES = {
    "cytoplasm": {"cytoplasm", "cytosol", "cyto", "细胞质", "胞质", "胞浆"},
    "nucleus": {"nucleus", "nuclear", "nuc", "细胞核", "核内"},
    "membrane": {"membrane", "plasma membrane", "cell membrane", "膜", "细胞膜", "质膜"},
    "outside": {"outside", "extra", "extracellular", "胞外", "细胞外"},
}
TRANSMEMBRANE = {
    "transmembrane receptor",
    "跨膜受体",
    "rtk",
    "gpcr",
    "ion channel",
    "离子通道",
    "receptor tyrosine kinase",
    "受体酪氨酸激酶",
    "g protein-coupled receptor",
    "g蛋白偶联受体",
}


def localization(key, node, name, place, regions):
    region = regions.get(place, {})
    tokens = {str(s).strip().casefold() for s in (place, region.get("label"), region.get("kind"))}
    location = next((k for k, v in REGION_NAMES.items() if v & tokens), None)
    if name in TRANSMEMBRANE and not node.get("membrane"):
        return (
            f"{key}: {name} without a membrane span, verify localization and specify membrane if supported"
        )
    if not location:
        return
    if name in {"transcription factor", "转录因子"} and location == "cytoplasm":
        return f"{key}: cytoplasmic transcription factor, check the reported state and whether nuclear entry is shown"
    if node["normalized_type"] in {"gene", "chromatin"} and location != "nucleus":
        return f"{key}: {name} in {place}, check organism, genome and compartment against the source"


def expand_transport(spec):
    from copy import deepcopy

    conflicts = []
    nodes = {n["id"]: n for n in spec["nodes"]}
    for e in spec["edges"]:
        if e["relation"] not in {"transport", "translocate"} or "location_of" not in e:
            continue
        src, base, region = e["from"], e["location_of"], e.get("to_region")
        if src not in nodes:
            raise ValueError(f"{e['id']}: unknown transport source {src}")
        source = nodes[src]
        valid_base = (
            isinstance(base, str) and base and base in (src, src.split("@")[0], source.get("canonical_id"))
        )
        if "to" not in e and valid_base and isinstance(region, str) and region:
            e["to"] = src.split("@")[0] + "@" + region
        if e.get("to") in nodes:
            target = nodes[e["to"]]
            if not valid_base or not region or (target.get("parent") or target.get("membrane")) != region:
                conflicts.append(
                    dict(
                        id=e["id"],
                        issue="check location_of and to_region against both declared transport instances",
                    )
                )
            continue
        if not valid_base or not isinstance(region, str) or not region:
            raise ValueError(
                f"{e['id']}: provide an existing destination or valid location_of and to_region"
            )
        dst = e["to"]
        if spec.get("layout") != "auto":
            raise ValueError(f"{e['id']}: give both transport instances with coordinates in manual layout")
        clone = deepcopy(source)
        for field in ("x", "y", "membrane", "parent"):
            clone.pop(field, None)
        clone.update(
            id=dst, parent=region, derived_from=src, refs=list(dict.fromkeys(source["refs"] + e["refs"]))
        )
        nodes[dst] = clone
        spec["nodes"].append(clone)
    return conflicts


def check(nodes, edges, regions, conflicts=None):
    warnings = []

    def flag(key, issue):
        if conflicts is None:
            warnings.append(f"{key}: {issue}")
        else:
            conflicts.append(dict(id=key, issue=issue))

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
            warnings.append(
                f"{key}: {raw!r} ({reason}); verify molecular identity before applying "
                "gene-symbol and modification-target checks"
            )
        node["normalized_type"] = kind
        types[key] = kind or name
        identity = node.get("canonical_id")
        if identity:
            identity_key = (node.get("species"), identity)
            previous = identities.setdefault(identity_key, (key, types[key]))
            if previous[1] != types[key]:
                warnings.append(
                    f"{key} and {previous[0]}: one canonical identifier used for distinct entity types"
                )
        if name in {"enzyme", "酶"}:
            warnings.append(
                f"{key}: generic enzyme classified provisionally, verify protein versus catalytic RNA"
            )
        if (
            types[key] == "gene"
            and node.get("official_symbol")
            and node["label"] != node["official_symbol"]
        ):
            warnings.append(
                f"{key}: displayed gene label differs from source-declared official_symbol; verify alias or formatting"
            )
        allowed = node.get("allowed_regions")
        place = node.get("parent") or node.get("membrane")
        if place is not None and place not in regions:
            raise ValueError(f"{key}: unknown region {place}")
        hint = localization(key, node, name, place, regions)
        if hint:
            warnings.append(hint)
        if allowed is not None and (
            not isinstance(allowed, list)
            or any(not isinstance(r, str) or r not in regions for r in allowed)
        ):
            flag(key, "allowed_regions must list declared region IDs")
        elif allowed is not None and place not in allowed:
            flag(
                key, "location contradicts the source-declared allowed_regions, check the source and parent"
            )
        spellings = node.get("aliases", [])
        if not isinstance(spellings, list):
            raise ValueError(f"{key}: aliases must be a list")
        for label in sorted({node["label"], *spellings}):
            aliases[(node.get("species"), label.casefold())].append(key)
        if node.get("members"):
            if (
                types[key] not in {"complex", "family"}
                or not isinstance(node["members"], list)
                or any(not isinstance(m, str) or m == key or m not in nodes for m in node["members"])
            ):
                flag(key, "verify complex/family member IDs against the source")
        if types[key] == "process":
            node.setdefault("radius", 0)
    for (_, label), keys in aliases.items():
        if len({types[key] for key in keys}) > 1:
            warnings.append(
                f"{label}: shared display name or alias across types {keys}; verify identity against source"
            )
    roles = defaultdict(set)
    for edge in edges:
        src, dst, relation = edge["from"], edge["to"], edge["relation"]
        a, b = nodes[src], nodes[dst]
        if (
            relation in {"phosphorylate", "ubiquitinate", "dephosphorylate", "acetylate", "glycosylate"}
            and types[dst] == "gene"
        ):
            warnings.append(
                f"{edge['id']}: target is labelled as a gene; verify whether the source refers to a gene product"
            )
        if relation == "transcribe" and types[dst] not in {
            "rna",
            "mrna",
            "mirna",
            "lncrna",
            "trna",
            "rrna",
            "process",
        }:
            warnings.append(f"{edge['id']}: check transcription direction and RNA product")
        if relation == "translate" and types[dst] not in {"protein", "peptide", "process"}:
            warnings.append(f"{edge['id']}: check translation direction and protein product")
        if relation in {"transport", "translocate"}:
            if src == dst:
                flag(edge["id"], "transport needs two location-specific instances, check endpoints")
            for field in ("canonical_id", "species"):
                if a.get(field) and b.get(field) and a[field] != b[field]:
                    flag(edge["id"], f"transport {field} conflicts, verify identity at both endpoints")
            pa, pb = (n.get("parent") or n.get("membrane") for n in (a, b))
            if pa and pa == pb:
                warnings.append(
                    f"{edge['id']}: transport endpoints share a drawn compartment; verify sublocations"
                )
            if not (pa and pb and a.get("canonical_id") and b.get("canonical_id")):
                warnings.append(f"{edge['id']}: transport identity or location requires source review")
        if relation in {"substrate", "catalyze", "product"}:
            process = src if relation == "product" else dst
            if types[process] != "process":
                flag(edge["id"], f"{relation} points in the wrong direction or lacks a process node")
            roles[process].add(relation)
    for key in nodes:
        if types[key] == "process" and not {"substrate", "product"} <= roles[key]:
            warnings.append(f"{key}: reaction has an unspecified input or output; check source scope")
    return warnings
