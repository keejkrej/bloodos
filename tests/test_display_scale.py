"""Check pane and search borders in the actual offscreen desktop renderer."""
from pathlib import Path
import subprocess
import tempfile

from PIL import Image


DESKTOP = Path(__file__).resolve().parents[1] / "out/bloodos"


def check_borders(path, width, height, scale, theme):
    with Image.open(path) as image:
        assert image.size == (width * scale, height * scale), (path.name, image.size)

        def edge(x, y, dx, dy, colors):
            # Sample three physical pixels, outside, on and inside a straight edge.
            for offset, level in zip((-1, 0, 1), colors):
                point = x + dx * offset, y + dy * offset
                pixel = image.getpixel(point)
                # Allow for the shadow darkening the background by a few levels.
                assert all(abs(c - level) <= 5 for c in pixel[:3]), (path.name, point, pixel, level)

        # The pane has an 8 pt margin and starts after the 240 pt sidebar.
        margin = 8 * scale
        x, y = image.width // 2 + 120 * scale, image.height // 2
        pane = (8, 48, 22) if theme == "dark" else (250, 220, 255)
        edge(240 * scale + margin, y, 1, 0, pane)
        edge(image.width - margin - 1, y, -1, 0, pane)
        edge(x, margin, 0, 1, pane)
        edge(x, image.height - margin - 1, 0, -1, pane)

        # The welcome search box spans 36 pt below the 48 pt header.
        search = (22, 45, 36) if theme == "dark" else (255, 229, 250)
        edge(x, 56 * scale, 0, 1, search)
        edge(x, 92 * scale - 1, 0, -1, search)


def main():
    driver = next(Path("/usr/share/vulkan/icd.d").glob("lvp_icd*.json"), None)
    if not driver:
        raise SystemExit("Install the Mesa lavapipe Vulkan driver")
    with tempfile.TemporaryDirectory() as work:
        env = dict(HOME=work, XDG_RUNTIME_DIR=work, PATH="/usr/bin:/bin", LANG="C.UTF-8",
                   VK_DRIVER_FILES=str(driver), LIBGL_ALWAYS_SOFTWARE="1")
        for width, height in ((800, 600), (1440, 900)):
            for theme in ("light", "dark"):
                for scale in (1, 2):
                    path = Path(work) / f"{width}x{height}-{theme}-{scale}x.png"
                    args = [DESKTOP, "--headless-render", path, "--width", str(width),
                            "--height", str(height), f"--{theme}"]
                    if scale == 1:
                        args.append("--scale-1x")
                    subprocess.run(args, cwd=work, env=env, check=True, timeout=30)
                    check_borders(path, width, height, scale, theme)


if __name__ == "__main__":
    main()
