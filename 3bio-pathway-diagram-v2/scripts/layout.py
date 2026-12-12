"""Deterministic placement and rectilinear routing for a newly drawn pathway."""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import product
from math import ceil, sqrt
from unicodedata import east_asian_width

from figure_model import box, center, number, point, positive


def extent(label, size):
    lines = str(label).splitlines() or [""]
    units = max(sum(1 if east_asian_width(c) in "WF" else 0.62 for c in line) for line in lines)
    return ceil(units * size), ceil(1.3 * size * len(lines))


def overlap(a, b, pad=0):
    x, y, w, h = a
    u, v, s, t = b
    return x < u+s+pad and u < x+w+pad and y < v+t+pad and v < y+h+pad


def rank_nodes(nodes, edges):
    graph = {key: [] for key in nodes}
    for e in edges:
        if e["relation"] not in {"bind", "associate", "reversible"}:
            graph[e["from"]].append((e["to"], e["id"]))
    active, done, backwards, order = set(), set(), set(), []
    def visit(key):
        active.add(key)
        for target, eid in graph[key]:
            if target in active:
                backwards.add(eid)
            elif target not in done:
                visit(target)
        active.remove(key)
        done.add(key)
        order.append(key)
    for key in nodes:
        if key not in done:
            visit(key)
    ranks = dict.fromkeys(nodes, 0)
    for key in reversed(order):
        for target, eid in graph[key]:
            if eid not in backwards:
                ranks[target] = max(ranks[target], ranks[key]+1)
    return ranks, backwards


def place(spec):
    pinned_regions = {r["id"] for r in spec.get("regions", []) if "x" in r}
    nodes = {n["id"]: n for n in spec["nodes"]}
    regions = {r["id"]: r for r in spec.get("regions", [])}
    ranks, feedback = rank_nodes(nodes, spec["edges"])
    bands = defaultdict(list)
    membrane = set()
    fixed = {}
    for key, n in nodes.items():
        if ("x" in n) != ("y" in n):
            raise ValueError(f"{key}: provide both x and y to pin a node")
        tw, th = extent(n["label"], positive(n.get("size", 17)))
        n.setdefault("w", max(100, tw+36))
        n.setdefault("h", max(44, th+20))
        if "x" in n:
            fixed[key] = box(n)
        band = n.get("membrane", n.get("parent"))
        if band is not None and band not in regions:
            raise ValueError(f"{key}: unknown region {band}")
        if "membrane" in n:
            membrane.add(band)
        bands[band].append(n)
    cell_w = max((positive(n["w"]) for n in nodes.values()), default=100)+112
    cell_h = max((positive(n["h"]) for n in nodes.values()), default=44)+72
    occupied = list(fixed.values())
    y = 54
    right = 0
    for band in [*regions, None]:
        members = bands[band]
        if band is None and not members:
            continue
        r = regions.get(band, {})
        pinned = all(k in r for k in ("x","y","w","h"))
        if not pinned and any(k in r for k in ("x","y","w","h")):
            raise ValueError(f"{band}: give a complete region box or omit its geometry")
        if r.get("parent") and not pinned:
            raise ValueError(f"{band}: nested regions need explicit region boxes")
        if pinned:
            bx, by, bw, bh = box(r)
        else:
            bx, by = 24, y
        # Leave the upper left of each region free for its name.
        pad = max(32, extent(r.get("label",""), r.get("size",14))[0]+24) if band in membrane else 38
        levels = sorted({ranks[n["id"]] for n in members})
        slots = defaultdict(int)
        for n in members:
            key = n["id"]
            if key in fixed:
                continue
            col = levels.index(ranks[key])
            if band in membrane:
                col = members.index(n)
            row = slots[col]
            while True:
                x = bx+pad+col*cell_w
                top = (by+(bh if pinned else 20)/2-n["h"]/2 if band in membrane
                       else by+42+row*cell_h)
                candidate = x, top, n["w"], n["h"]
                if not any(overlap(candidate, prev, 12) for prev in occupied):
                    break
                if band in membrane:
                    col += 1
                else:
                    row += 1
            n.update(x=x, y=top)
            slots[col] = row+1
            occupied.append(candidate)
        if not pinned:
            bw = max([250, *(n["x"]+n["w"]-bx+44 for n in members)])
            bh = 20 if band in membrane else max([64, *(n["y"]+n["h"]-by+34 for n in members)])
            if band is not None:
                r.update(x=bx,y=by,w=bw,h=bh)
        right = max(right, bx+bw)
        y = max(y, by+bh+56)
    for r in regions.values():
        if r["id"] not in pinned_regions:
            r["w"] = right-r["x"]
    return nodes, feedback, fixed, right, y


def clear(a, b, boxes):
    x,y = a
    u,v = b
    if x == u:
        return all(not (l < x < l+w and min(y,v) < t+h and max(y,v) > t) for l,t,w,h in boxes)
    if y == v:
        return all(not (t < y < t+h and min(x,u) < l+w and max(x,u) > l) for l,t,w,h in boxes)
    return False


def orthogonal(start, end, boxes, used):
    # Grid channels coincide with obstacle margins; direction changes carry a bend cost.
    xs = sorted({start[0],end[0],*(v for x,y,w,h in boxes for v in (x,x+w))})
    ys = sorted({start[1],end[1],*(v for x,y,w,h in boxes for v in (y,y+h))})
    ix, iy = {v:i for i,v in enumerate(xs)}, {v:i for i,v in enumerate(ys)}
    first = (start, -1)
    q = [(0,first)]
    best, prev = {first:0}, {}
    while q:
        cost, state = heappop(q)
        if cost != best[state]:
            continue
        (x,y), axis = state
        if (x,y) == end:
            path = []
            while state != first:
                path.append(state[0])
                state = prev[state]
            return [start,*reversed(path)]
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            i,j = ix[x]+dx, iy[y]+dy
            if not (0 <= i < len(xs) and 0 <= j < len(ys)):
                continue
            pos = xs[i],ys[j]
            if not clear((x,y),pos,boxes):
                continue
            direction = int(dx == 0)
            length = abs(x-pos[0])+abs(y-pos[1])
            weight = length + (20 if axis not in {-1,direction} else 0)
            for a,b in used:
                if x == pos[0] == a[0] == b[0]:
                    weight += 2*max(0,min(max(y,pos[1]),max(a[1],b[1]))-max(min(y,pos[1]),min(a[1],b[1])))
                if y == pos[1] == a[1] == b[1]:
                    weight += 2*max(0,min(max(x,pos[0]),max(a[0],b[0]))-max(min(x,pos[0]),min(a[0],b[0])))
            nxt = pos,direction
            if cost+weight < best.get(nxt,float("inf")):
                best[nxt],prev[nxt] = cost+weight,state
                heappush(q,(cost+weight,nxt))
    raise ValueError("no clear edge route; space the pinned objects farther apart")


def ports(n):
    x,y,w,h = box(n)
    cx,cy = center((x,y,w,h))
    return [(cx,y),(x+w,cy),(cx,y+h),(x,cy)]


def available_port(node, side, uses):
    # A second edge on the same face receives a separate physical port.
    x,y,w,h = box(node)
    cx,cy = center((x,y,w,h))
    if uses == 0:
        return ports(node)[side]
    level = (uses+1)//2
    fraction = (1 if uses%2 else -1) * (1 - 0.5**level) * 0.82
    scale = sqrt(1-fraction*fraction) if node.get("shape")=="ellipse" else 1
    if side in (0,2):
        return cx+fraction*w/2,cy+(-1 if side==0 else 1)*h/2*scale
    return cx+(1 if side==1 else -1)*w/2*scale,cy+fraction*h/2


def compact(points):
    result = []
    for p in points:
        if result and p == result[-1]:
            continue
        if len(result)>=2:
            a,b=result[-2:]
            if (a[0] == b[0] == p[0] and (b[1]-a[1])*(p[1]-b[1])>=0 or
                a[1] == b[1] == p[1] and (b[0]-a[0])*(p[0]-b[0])>=0):
                result.pop()
        result.append(p)
    return result


def auto_layout(spec, relations):
    nodes, feedback, fixed, right, bottom = place(spec)
    boxes = [box(n) for n in nodes.values()]
    labels = []
    for r in spec.get("regions",[]):
        w,h = extent(r.get("label",""),r.get("size",14))
        labels.append((r["x"]+9,r["y"]+2,w+6,h+5))
    used, routes, warnings = [], {}, []
    port_use = defaultdict(int)
    for e in spec["edges"]:
        a,b = nodes[e["from"]],nodes[e["to"]]
        if any(k in e for k in ("via","start","end")):
            routes[e["id"]] = {"origin":"explicit"}
            continue
        ax,ay = center(box(a))
        bx,by = center(box(b))
        dx,dy = bx-ax,by-ay
        if e["id"] in feedback:
            sides = (1,1) if a is not b else (1,0)
        elif abs(dx)>=abs(dy):
            sides = (1,3) if dx>=0 else (3,1)
        else:
            sides = (2,0) if dy>=0 else (0,2)
        # Prefer distinct endpoints; shared shafts make an association look directed.
        pairs = [(i,j) for i in range(4) for j in range(4) if a is not b or i!=j]
        def preference(pair):
            i,j = pair
            occupied = port_use[a["id"],i] + port_use[b["id"],j]
            distance = sum(abs(v-w) for v,w in zip(ports(a)[i],ports(b)[j]))
            return (occupied, (i != sides[0]) + (j != sides[1]), distance, pair)
        vectors = [(0,-1),(1,0),(0,1),(-1,0)]
        margin = max(18,6*positive(e.get("line_width",2))+8)
        def offset(p, side, amount):
            u,v = vectors[side]
            return p[0]+amount*u,p[1]+amount*v
        obstacles = [(x-8,y-8,w+16,h+16) for x,y,w,h in boxes] + labels
        lanes = [(min(u[0],v[0])-5,min(u[1],v[1])-5,abs(u[0]-v[0])+10,abs(u[1]-v[1])+10)
                 for u,v in used]
        ranked_pairs = sorted(pairs,key=preference)
        for protect_lanes,(i,j) in product((True, False), ranked_pairs):
            start = available_port(a,i,port_use[a["id"],i])
            end = available_port(b,j,port_use[b["id"],j])
            if e["relation"] == "inhibit":
                end = offset(end,j,4)
            p,q = offset(start,i,margin),offset(end,j,margin)
            if min(*p,*q) < 2:
                continue
            if not clear(start,p,[box(n) for n in nodes.values() if n is not a]+labels):
                continue
            if not clear(end,q,[box(n) for n in nodes.values() if n is not b]+labels):
                continue
            if protect_lanes and not (clear(start,p,lanes) and clear(end,q,lanes)):
                continue
            try:
                middle = orthogonal(p,q,obstacles+lanes if protect_lanes else obstacles,used)
            except ValueError:
                continue
            path = compact([start,*middle,end])
            port_use[a["id"],i] += 1
            port_use[b["id"],j] += 1
            break
        else:
            raise ValueError(f"{e['id']}: no clear route; adjust pinned geometry or provide via")
        if used and not protect_lanes:
            warnings.append(f"{e['id']}: a separate routing lane was unavailable; inspect nearby connections")
        e.update(start=start,end=end,via=path[1:-1])
        used.extend(zip(path,path[1:]))
        routes[e["id"]] = {"origin":"auto-layout","points":path,"feedback":e["id"] in feedback}
        if "label_at" not in e:
            tw,th = extent(e.get("label") or relations[e["relation"]][1], e.get("size",13))
            found = False
            for u,v in sorted(zip(path,path[1:]),key=lambda pair:-sum(abs(j-k) for j,k in zip(*pair))):
                for t in (0.5,0.35,0.65):
                    cx,cy = u[0]+t*(v[0]-u[0]),u[1]+t*(v[1]-u[1])
                    candidates = [(cx,cy-6),(cx,cy+th+3)] if u[1]==v[1] else [(cx+tw/2+6,cy+4),(cx-tw/2-6,cy+4)]
                    for x,y in candidates:
                        rect = x-tw/2,y-th,tw,th
                        if (min(rect[:2])>=0 and not any(overlap(rect,o,2) for o in boxes+labels)
                                and all(clear(m,n,[rect]) for m,n in used)):
                            e["label_at"] = x,y
                            labels.append(rect)
                            found = True
                            break
                    if found: break
                if found: break
            if not found:
                warnings.append(f"{e['id']}: place label_at explicitly; nearby label space is occupied")
    legend = spec.setdefault("legend",{})
    right = max([right, *(p[0] for segment in used for p in segment), *(x+w for x,y,w,h in labels)])
    bottom = max([bottom, *(p[1] for segment in used for p in segment), *(y+h for x,y,w,h in labels)])
    lx,ly = point(legend.setdefault("at",[right+36,72]))
    verbs = [e.get("label") or relations[e["relation"]][1] for e in spec["edges"]]
    legend_width = max((extent(v+" "+legend.get("proposed_suffix","(proposed)"),15)[0] for v in verbs),default=0)
    spec.setdefault("view",[max(360,right+24,lx+legend_width+84),
                            max(220,bottom+12,ly+len(verbs)*legend.get("row_height",32)+20)])
    return {"mode":"auto", "nodes":{k:{"bounds":box(n),"origin":"explicit" if k in fixed else "auto-layout"}
                                     for k,n in nodes.items()}, "edges":routes}, warnings
