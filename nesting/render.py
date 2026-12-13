"""Vẽ lời giải ra SVG.  python render.py input.json output.json out.svg"""
import json
import sys


def render(inp, out, scale=0.2):
    L, W = inp["L"], inp["W"]
    radius = {p["id"]: p.get("radius") for p in inp["pieces"]}
    w, h = L * scale, W * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
             f'viewBox="0 0 {L} {W}"><g transform="translate(0,{W}) scale(1,-1)">',
             f'<rect width="{L}" height="{W}" fill="#f4f1ea" stroke="#333" stroke-width="2"/>']
    for p in out["placements"]:
        hue = (p["set_id"] * 47) % 360
        style = f'fill="hsl({hue},45%,62%)" stroke="#222" stroke-width="0.8"'
        if "vertices" in p:
            pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in p["vertices"])
            parts.append(f'<polygon points="{pts}" {style}/>')
        else:
            cx, cy = p["center"]
            parts.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius[p["piece_id"]]}" {style}/>')
    parts.append("</g></svg>")
    return "\n".join(parts)


if __name__ == "__main__":
    inp = json.load(open(sys.argv[1], encoding="utf-8"))
    out = json.load(open(sys.argv[2], encoding="utf-8"))
    open(sys.argv[3], "w", encoding="utf-8").write(render(inp, out))
