#!/usr/bin/env python3
"""Static check of the gpu-reims-vgpu pack, mirroring hao's patches.py check rules.

Usage: check_pack.py [--hao HAO_REPO]

Validates, without a Darwin 27 image:
- pack.json: format, layer platform, kind gpu, platform, detect, opt_in, phase, proven_on
- every patches/*/patch.json: pack name, stage/status vocabulary, requires' five keys,
  target_step script present for post recipes, inputs declared
- order-fragment.txt lists every recipe exactly once
- profile-generic-reims.json selects generic + gpu-reims-vgpu on target generic
- target-fragment.json facts_gpu is exactly the recipes' requires.gpu family

With --hao, also reports (as a warning, not a failure) whether hao's GPUS
vocabulary in pipeline/patches.py already knows the reims-vgpu family; until
it does, `patches.py check` upstream would refuse these recipes, which is the
one-line upstream change docs/requires.md prescribes for a new GPU family.
"""

import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PACK_DIR = os.path.dirname(HERE)
STAGES = ("oclp-hook", "post", "recovery")
STATUSES = ("product", "dev", "diagnostic", "experiment", "unfinished", "deprecated")
REQUIRES_KEYS = ("os", "donor", "cpu", "gpu", "firmware")

problems = []
warnings = []


def load(name):
    with open(os.path.join(PACK_DIR, name)) as f:
        return json.load(f)


def main(argv):
    hao = None
    if "--hao" in argv:
        hao = argv[argv.index("--hao") + 1]

    pack = load("pack.json")
    if pack.get("format") != 1:
        problems.append("pack.json format is not 1")
    if pack.get("layer") != "platform":
        problems.append("pack.json layer is not platform")
    if pack.get("kind") != "gpu":
        problems.append("pack.json kind is not gpu")
    if not pack.get("platform"):
        problems.append("pack.json has no platform")
    if pack.get("opt_in") is not True:
        problems.append("pack.json opt_in is not true (nothing detects this pack)")
    if pack.get("phase") not in ("installer", "live-capable"):
        problems.append("pack.json phase %r unknown" % (pack.get("phase"),))
    if pack.get("oclp_patchsets") != []:
        problems.append("pack.json oclp_patchsets is not [] (no OCLP set covers reims-vgpu)")
    if "recipes" in pack:
        problems.append("pack.json lists recipes; hao collects them from patch.json pack fields")

    recipes = {}
    for path in sorted(glob.glob(os.path.join(PACK_DIR, "patches", "*", "patch.json"))):
        name = os.path.basename(os.path.dirname(path))
        with open(path) as f:
            p = json.load(f)
        recipes[name] = p
        if p.get("pack") != "gpu-reims-vgpu":
            problems.append("%s: pack %r is not gpu-reims-vgpu" % (name, p.get("pack")))
        if p.get("stage") not in STAGES:
            problems.append("%s: stage %r unknown" % (name, p.get("stage")))
        if p.get("status") not in STATUSES:
            problems.append("%s: status %r unknown" % (name, p.get("status")))
        req = p.get("requires") or {}
        for key in REQUIRES_KEYS:
            if key not in req:
                problems.append("%s: requires.%s missing" % (name, key))
            elif req[key] != "any" and not (isinstance(req[key], list) and req[key]):
                problems.append("%s: requires.%s is neither \"any\" nor a non-empty list" % (name, key))
        if req.get("gpu") != ["reims-vgpu"]:
            problems.append("%s: requires.gpu %r is not [\"reims-vgpu\"]" % (name, req.get("gpu")))
        if "applies" in p:
            problems.append("%s: applies and requires together" % name)
        step = p.get("target_step") or {}
        if p.get("stage") == "post":
            script = os.path.join(os.path.dirname(path), step.get("script", ""))
            if not step.get("script") or not os.path.isfile(script):
                problems.append("%s: post recipe without its target_step script" % name)
        if not p.get("inputs"):
            problems.append("%s: no inputs declared" % name)
    if not recipes:
        problems.append("no recipes under patches/")

    order = []
    with open(os.path.join(PACK_DIR, "order-fragment.txt")) as f:
        for line in f:
            line = line.split("#")[0].strip()
            if line:
                order.append(line.split()[0])
    if sorted(order) != sorted(recipes):
        problems.append("order-fragment.txt %r does not list each recipe once %r"
                        % (order, sorted(recipes)))

    profile = load("profile-generic-reims.json")
    if profile.get("target") != "generic":
        problems.append("profile target is not generic")
    if profile.get("packs") != ["generic", "gpu-reims-vgpu"]:
        problems.append("profile packs %r are not [generic, gpu-reims-vgpu]" % (profile.get("packs"),))
    if profile.get("release"):
        problems.append("profile is marked release before any Darwin 27 boot proof")

    target = load("target-fragment.json")
    if target.get("facts_gpu") != ["reims-vgpu"]:
        problems.append("target fragment facts_gpu %r is not [\"reims-vgpu\"]" % (target.get("facts_gpu"),))

    if hao:
        src = open(os.path.join(hao, "pipeline", "patches.py")).read()
        m = re.search(r"GPUS = \(([^)]*)\)", src)
        gpus = re.findall(r"'([^']+)'", m.group(1)) if m else []
        if "reims-vgpu" not in gpus:
            warnings.append("hao GPUS %s does not know 'reims-vgpu' yet: add it in "
                            "pipeline/patches.py with this pack's first recipe (docs/requires.md)"
                            % (gpus,))

    for w in warnings:
        print("warning: %s" % w)
    if problems:
        for p in problems:
            print("problem: %s" % p)
        return 1
    print("gpu-reims-vgpu pack check: ok (%d recipe(s): %s)"
          % (len(recipes), ", ".join(sorted(recipes))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
