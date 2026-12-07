"""تسجيل ردود Claude وإعادتها للعرض بلا إنترنت (الردود فقط، لا مفاتيح ولا ترويسات)."""
import json
from pathlib import Path
from types import SimpleNamespace

DEFAULT_REPLAY_DIR = Path(__file__).parent / "recorded" / "claude" / "case1"


def build_response_path(folder: Path, number: int) -> Path:
    """مسار الرد رقم number (001.json ...)."""
    return Path(folder) / f"{number:03d}.json"


def convert_response_to_dict(response) -> dict:
    """يحول رد Claude إلى قاموس JSON (model_dump إن وُجدت)."""
    if hasattr(response, "model_dump"):
        return response.model_dump(mode="json")
    return json.loads(json.dumps(response, default=lambda item: vars(item)))


def convert_dict_to_response(data: dict):
    """يبني رداً بنفس الوصول بالسمات (.type .text .name .input .id .stop_reason .usage)."""
    try:
        from anthropic.types import Message
        return Message.model_validate(data)
    except Exception:
        return convert_to_namespace(data)


def convert_to_namespace(value):
    """احتياطي: قواميس وقوائم متداخلة إلى كائنات بسمات."""
    if isinstance(value, dict):
        # input يبقى قاموساً كما في الرد الحقيقي (وسائط الأداة)
        return SimpleNamespace(**{key: item if key == "input" else convert_to_namespace(item)
                                  for key, item in value.items()})
    if isinstance(value, list):
        return [convert_to_namespace(item) for item in value]
    return value


class RecordingClient:
    """يستدعي العميل الحقيقي ويحفظ كل رد في folder/NNN.json ثم يعيده."""

    def __init__(self, real_client, folder):
        self.real_client = real_client
        self.folder = Path(folder)
        self.counter = 0
        self.messages = self

    def create(self, **kwargs):
        response = self.real_client.messages.create(**kwargs)
        self.counter += 1
        self.folder.mkdir(parents=True, exist_ok=True)
        path = build_response_path(self.folder, self.counter)
        path.write_text(json.dumps(convert_response_to_dict(response), ensure_ascii=False, indent=1),
                        encoding="utf-8")
        return response


class ReplayClient:
    """يعيد الردود المسجلة بالترتيب، وعند نفادها يرفع RuntimeError."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.counter = 0
        self.messages = self

    def create(self, **kwargs):
        path = build_response_path(self.folder, self.counter + 1)
        if not path.exists():
            raise RuntimeError("no more recorded Claude responses for this demo")
        self.counter += 1
        return convert_dict_to_response(json.loads(path.read_text(encoding="utf-8")))
