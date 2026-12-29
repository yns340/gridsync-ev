"""Entegre uygulamanın OpenAPI belgesine #24–26 ve #12 kuyruk seçeneğini ekler."""

from routes.docs_routes import (
    AMOUNT, BOOLEAN, ERRORS, INTEGER, TEXT, TIME, UUID, VERSION,
    body, json_content, nullable, obj, path_id, ref,
)


def _response(description, schema):
    return {"description": description, "content": json_content(ref(schema))}


def _operation(name, tag, summary, roles, detail, id_schema, success, request=None):
    errors = (400, 401, 403, 404, 409) if request else (401, 403, 404)
    operation = {
        "operationId": name, "tags": [tag], "summary": summary,
        "description": f"**Sorumlu:** Kerem  \n**İzinli roller:** {roles}\n\n{detail}",
        "security": [{"BearerAuth": []}],
        "parameters": [path_id("id", id_schema)],
        "responses": {**success, **{str(c): _response(ERRORS[c], "Error") for c in errors}},
    }
    if request:
        operation["requestBody"] = {"required": True, "content": json_content(ref(request))}
    return operation


def extend_spec(spec: dict) -> dict:
    resolution = {
        "resolution_id": UUID, "event_type": {"type": "string", "enum": ["START", "STOP"]},
        "reason": {"type": "string", "minLength": 1, "maxLength": 500},
    }
    reading = {"occurred_at": TIME, "meter_kwh": AMOUNT}
    # Şema sözlüğünü değiştirerek genişletme. build_spec() özgün sözlüğü paylaşır.
    spec["components"]["schemas"] = {
        **spec["components"]["schemas"],
        "ResolutionRequest": body({**resolution, **reading}, (*resolution, *reading)),
        "Resolution": obj({
            **resolution, "admin_user_id": INTEGER, "resolved_at": TIME, "duplicate": BOOLEAN,
            "before": obj({key: nullable(value) for key, value in reading.items()}),
            "after": obj(reading), "session": ref("Session"),
        }),
        "AppliedPlanRequest": body({"plan_version": VERSION}, ("plan_version",)),
        "AppliedPlan": obj({"station_id": TEXT, "plan_version": VERSION, "applied_at": TIME}),
        "ScheduleJob": obj({
            "id": UUID, "status": {"type": "string",
                                   "enum": ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]},
            "created_at": TIME, "started_at": nullable(TIME), "finished_at": nullable(TIME),
            "plan_version": nullable(VERSION), "error": nullable(TEXT),
        }),
    }

    paths = spec["paths"]
    paths["/api/sessions/{id}/resolutions"] = {"post": _operation(
        "post_sessions_id_resolutions", "Sessions", "#24 · Oturum ölçümünü düzelt", "admin",
        "Eksik veya hatalı ölçümü gerekçesiyle kaydeder. Tekrarda aynı resolution_id kullanılır.",
        UUID, {"201": _response("Düzeltme kaydedildi", "Resolution"),
               "200": _response("Aynı düzeltme daha önce kaydedildi", "Resolution")},
        "ResolutionRequest",
    )}
    paths["/api/stations/{id}/applied-plan"] = {"put": _operation(
        "put_stations_id_applied_plan", "Stations", "#25 · Uygulanan planı bildir",
        "station (yalnızca kendi istasyonu)",
        "İstasyon #13 ile aldığı güncel ve geçerli sürümü bildirir. Tekrarlar ilk zamanı korur.",
        TEXT, {"200": _response("Uygulama bildirimi kaydedildi", "AppliedPlan")},
        "AppliedPlanRequest",
    )}
    paths["/api/schedule-jobs/{id}"] = {"get": _operation(
        "get_schedule_jobs_id", "Schedules", "#26 · Planlama işinin durumunu oku",
        "admin, fleet_manager (yalnızca kendi işleri)",
        "İş başarıyla tamamlandığında plan_version, hata halinde error alanı doludur.",
        UUID, {"200": {**_response("Planlama işi", "ScheduleJob"), "headers": {
            "Retry-After": {"description": "İş sürerken yeniden sorgulama aralığı (saniye)",
                            "schema": INTEGER},
        }}},
    )}

    generate = paths["/api/schedules/generate"]["post"]
    generate["parameters"] = [
        {"name": "Prefer", "in": "header", "required": False,
         "schema": {"type": "string", "enum": ["respond-async"]},
         "description": "Planı arka planda üretir. Başlık yoksa plan doğrudan döner."},
        {"name": "Idempotency-Key", "in": "header", "required": False, "schema": UUID,
         "description": "Asenkron isteği aynı kullanıcı ve süreyle yinelerken aynı UUID’yi kullanın."},
    ]
    generate["responses"]["202"] = {
        **_response("İstek kabul edildi. İşin durumunu #26 ile izleyin.", "ScheduleJob"),
        "headers": {
            "Location": {"description": "İşin durum adresi", "schema": TEXT},
            "Preference-Applied": {"schema": {"type": "string", "enum": ["respond-async"]}},
        },
    }
    return spec
