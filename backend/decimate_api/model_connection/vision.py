import base64
import json
from asyncio import timeout
from io import BytesIO
from secrets import SystemRandom

from PIL import Image, ImageDraw

from .gateway import ImageUnsupported, ModelGatewayPort, ModelUnavailable, model_json
from .sessions import ModelSession


def challenge() -> tuple[str, list[str]]:
    rng = SystemRandom()
    image = Image.new("RGB", (360, 120), "white")
    draw = ImageDraw.Draw(image)
    expected = []
    colors = rng.sample(["red", "green", "blue", "orange", "purple"], 3)
    for x, color in zip((60, 180, 300), colors):
        shape = rng.choice(["circle", "square", "triangle"])
        box = (x - 40, 20, x + 40, 100)
        if shape == "circle":
            draw.ellipse(box, fill=color)
        elif shape == "triangle":
            draw.polygon([(x, 20), (x - 40, 100), (x + 40, 100)], fill=color)
        else:
            draw.rectangle(box, fill=color)
        expected.append(f"{color} {shape}")
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return base64.b64encode(buffer.getvalue()).decode("ascii"), expected


async def check_vision(session: ModelSession, client: ModelGatewayPort, *, force: bool) -> None:
    async with session.check_lock:
        if session.image_checked and not force:
            return
        photo, expected = challenge()
        session.image_support = "unknown"
        session.image_json = False
        try:
            async with timeout(30):
                reply = await client.complete(
                    session.connection,
                    'Describe the shapes from left to right. Return only a JSON object with key "objects" '
                    'and an array of three lowercase strings, each formatted as "color shape".',
                    "Colors: red, green, blue, orange, purple. Shapes: circle, square, triangle.",
                    max_tokens=512, photo=photo,
                )
            data = json.loads(model_json(reply[:4096]))
            objects = data.get("objects") if isinstance(data, dict) else None
            if isinstance(objects, list) and len(objects) == 3 and all(isinstance(s, str) for s in objects):
                session.image_json = True
                if [s.strip().lower() for s in objects] == expected:
                    session.image_support = "supported"
        except ImageUnsupported:
            session.image_support = "unsupported"
        except (TimeoutError, ModelUnavailable, ValueError, RecursionError):
            # Transport failures and ambiguous answers do not prove a lack of vision.
            pass
        session.image_checked = True
