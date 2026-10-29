from fastapi import APIRouter, HTTPException, Response

router = APIRouter()

PALETTE = ("#6E56CF", "#D9572A", "#2F8A50", "#3570BF", "#C93D6E", "#B7791F", "#1F8A9E")


def _color_for(handle: str) -> str:
    return PALETTE[int(handle[4:6], 16) % len(PALETTE)]


def _render_svg(handle: str) -> str:
    bits = int(handle[:4], 16)
    grid = []
    for row in range(5):
        a, b, c = [(bits >> (row * 3 + i)) & 1 for i in range(3)]
        grid.append([a, b, c, b, a])
    if sum(map(sum, grid)) < 9:
        for r in grid:
            r[2] = 1
    color = _color_for(handle)
    cells = "".join(
        f'<rect x="{30 + x * 8}" y="{30 + y * 8}" width="8" height="8" rx="1.5"/>'
        for y, row in enumerate(grid)
        for x, on in enumerate(row)
        if on
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" role="img" aria-label="Avatar">'
        '<circle cx="50" cy="50" r="49" fill="#FFFFFF" stroke="#E4DEF0" stroke-width="2"/>'
        f'<g fill="{color}">{cells}</g></svg>'
    )


@router.get("/avatar/{handle}.svg")
def avatar(handle: str):
    if len(handle) != 12 or any(c not in "0123456789abcdef" for c in handle):
        raise HTTPException(status_code=404)
    return Response(
        _render_svg(handle),
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
