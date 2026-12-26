"""حماية عامة لكل رد وطلب HTTP: رؤوس أمان ثابتة، وحد لحجم جسد الطلب قبل قراءته."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

# أطول بلاغ مسموح 20000 حرف، وكل حرف عربي في JSON قد يصير 6 بايت، فهذا يكفي ويزيد
MAX_JSON_BYTES = 256 * 1024
FILE_UPLOAD_PATH = "/api/notice-file"  # له حدّه الخاص، ويُقرأ على دفعات

# الصفحات مكتفية بذاتها: لا سكربت ولا اتصال خارج الخادم. blob: لعرض ملف البلاغ الذي اختاره الصيدلي
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'", "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:", "font-src 'self' data:", "connect-src 'self'", "frame-src blob:",
    "object-src blob:", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'self'"))
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "no-referrer",  # رابط الفرع فيه رمزه، فلا يخرج لأي موقع آخر
}


def find_body_problem(request: Request):
    """(status, detail) إن كان الجسد بلا طول معلن أو أكبر من المسموح، وإلا None."""
    if request.method in ("GET", "HEAD", "OPTIONS") or request.url.path == FILE_UPLOAD_PATH:
        return None
    if "transfer-encoding" in request.headers:
        return 411, "الطلب يحتاج Content-Length."
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or int(length) > MAX_JSON_BYTES:
        return 413, "الطلب أكبر من المسموح."
    return None


def describe_invalid_input(_request: Request, error: RequestValidationError) -> JSONResponse:
    """422 بسبب الرفض ومكانه فقط. لا نعيد المدخل نفسه: قد يكون رمز فرع، أو نصاً تالفاً يُسقط الرد."""
    return JSONResponse({"detail": [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]},
                        status_code=422)


def add_http_guard(app: FastAPI) -> None:
    """يضاف أخيراً ليكون الطبقة الخارجية: يحمي الصفحات والأخطاء أيضاً."""
    app.add_exception_handler(RequestValidationError, describe_invalid_input)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        problem = find_body_problem(request)
        response = (JSONResponse({"detail": problem[1]}, status_code=problem[0]) if problem
                    else await call_next(request))
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response
