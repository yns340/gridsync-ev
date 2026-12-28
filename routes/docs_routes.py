"""OpenAPI 3.0.3 belgesi ve Swagger UI. Ek Python paketi gerektirmez."""

from flask import Blueprint, Response, jsonify

docs_bp = Blueprint("docs", __name__, url_prefix="/api")

OWNERS = {
    "Yunus": {1, 2, 3, 4, 5, 11, 12, 13, 17, 18, 23},
    "Kerem": {6, 7, 8, 9, 10, 14, 15, 16, 19, 20, 21, 22},
}
ADMIN, MANAGERS = "admin", "admin, fleet_manager"
EVERYONE = "admin, fleet_manager, station (yalnızca kendi kayıtları)"

TEXT = {"type": "string"}
NUMBER = {"type": "number"}
INTEGER = {"type": "integer"}
BOOLEAN = {"type": "boolean"}
TIME = {"type": "string", "format": "date-time"}
UUID = {"type": "string", "format": "uuid"}
KWH_BY_VEHICLE = {"type": "object", "additionalProperties": NUMBER,
                  "description": "Araç kimliği -> kWh"}
STATION_STATUS = {"type": "string", "enum": ["ONLINE", "OFFLINE", "MAINTENANCE"]}
VERSION = {"type": "integer", "minimum": 1, "maximum": 2_147_483_647}
POWER = {"type": "number", "minimum": 0, "exclusiveMinimum": True, "description": "En fazla 3 ondalık"}
AMOUNT = {"type": "number", "minimum": 0, "description": "En fazla 3 ondalık"}


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def array(items):
    return {"type": "array", "items": items}


def nullable(schema):
    return {**schema, "nullable": True}


def obj(properties, required=(), example=None, **extra):
    schema = {"type": "object", "properties": properties, **extra}
    if required:
        schema["required"] = list(required)
    if example is not None:
        schema["example"] = example
    return schema


def body(properties, required=(), example=None):
    # API bilinmeyen alanları 400 ile reddeder.
    return obj(properties, required, example, additionalProperties=False)


CARBON_PERIOD = body(
    {"start_time": TIME, "end_time": TIME, "carbon_g_per_kwh": AMOUNT,
     "source": nullable({"type": "string", "maxLength": 100})},
    ("start_time", "end_time", "carbon_g_per_kwh"),
    {"start_time": "2027-01-10T18:00:00+03:00", "end_time": "2027-01-10T19:00:00+03:00",
     "carbon_g_per_kwh": 120.5, "source": "operator"},
)
VEHICLE_FIELDS = {
    "plate_number": {"type": "string", "maxLength": 20},
    "station_id": nullable(TEXT),
    "required_energy_kwh": AMOUNT,
    "available_from": TIME,
    "departure_time": TIME,
}
SESSION_FIELDS = {
    "id": UUID, "station_id": TEXT, "vehicle_id": INTEGER, "plan_version": nullable(INTEGER),
    "status": {"type": "string", "enum": ["PENDING", "ACTIVE", "CLOSED"]},
    "started_at": nullable(TIME), "stopped_at": nullable(TIME),
    "start_meter_kwh": nullable(NUMBER), "stop_meter_kwh": nullable(NUMBER),
    "energy_kwh": nullable(NUMBER),
}

SCHEMAS = {
    "Error": obj({"error": TEXT}, ("error",)),
    "RegisterRequest": obj(
        {"email": TEXT, "password": {"type": "string", "format": "password"}, "full_name": TEXT,
         "role": {"type": "string", "enum": ["fleet_manager", "station"]},
         "station_id": {"type": "string", "description": "station rolü için zorunlu"}},
        ("email", "password", "full_name", "role"),
        {"email": "manager@example.test", "password": "change-me", "full_name": "Filo Yöneticisi",
         "role": "fleet_manager"}),
    "LoginRequest": obj(
        {"email": TEXT, "password": {"type": "string", "format": "password"}},
        ("email", "password"), {"email": "admin@gridsync.local", "password": ""}),
    "Token": obj({"access_token": TEXT, "token_type": {"type": "string", "enum": ["Bearer"]}}),
    "User": obj({"id": INTEGER, "email": TEXT, "full_name": TEXT,
                 "role": {"type": "string", "enum": ["admin", "fleet_manager", "station"]},
                 "station_id": nullable(TEXT), "created_at": TIME}),
    "UserUpdate": body(
        {"full_name": {"type": "string", "minLength": 1, "maxLength": 120},
         "password": {"type": "string", "format": "password", "minLength": 6}},
        example={"full_name": "Yeni Ad"}),
    "Station": obj({"id": TEXT, "name": TEXT, "rated_power_kw": NUMBER, "status": STATION_STATUS,
                    "created_at": TIME}),
    "StationCreate": body(
        {"id": {"type": "string", "maxLength": 50}, "name": {"type": "string", "maxLength": 120},
         "rated_power_kw": POWER, "status": STATION_STATUS},
        ("id", "name", "rated_power_kw"), {"id": "ST-01", "name": "Depo 1", "rated_power_kw": 22}),
    "StationUpdate": body(
        {"name": {"type": "string", "maxLength": 120}, "rated_power_kw": POWER,
         "status": STATION_STATUS}, example={"status": "OFFLINE"}),
    "Vehicle": obj({"id": INTEGER, **VEHICLE_FIELDS, "archived_at": nullable(TIME)}),
    "VehicleCreate": body(
        VEHICLE_FIELDS,
        ("plate_number", "required_energy_kwh", "available_from", "departure_time"),
        {"plate_number": "06EV001", "station_id": "ST-01", "required_energy_kwh": 18,
         "available_from": "2027-01-10T18:00:00+03:00",
         "departure_time": "2027-01-10T20:00:00+03:00"}),
    "VehicleUpdate": body(VEHICLE_FIELDS, example={"departure_time": "2027-01-10T19:30:00+03:00"}),
    "Depot": obj({"max_power_kw": NUMBER, "updated_at": TIME}),
    "DepotUpdate": body({"max_power_kw": POWER}, ("max_power_kw",), {"max_power_kw": 50}),
    "CarbonPeriodInput": CARBON_PERIOD,
    "CarbonImport": {"oneOf": [
        ref("CarbonPeriodInput"),
        body({"periods": {**array(ref("CarbonPeriodInput")), "minItems": 1}}, ("periods",)),
        {**array(ref("CarbonPeriodInput")), "minItems": 1},
    ]},
    "CarbonImportResult": obj({"imported": INTEGER, "periods": array(obj({
        "id": INTEGER, "start_time": TIME, "end_time": TIME, "carbon_g_per_kwh": NUMBER,
        "source": nullable(TEXT), "created_at": TIME}))}),
    "ScheduleRequest": body(
        {"validity_minutes": {"type": "integer", "minimum": 1, "maximum": 1440, "default": 60}},
        example={"validity_minutes": 60}),
    "Allocation": obj({"start": TIME, "end": TIME, "vehicle_id": INTEGER, "energy_kwh": NUMBER,
                       "power_kw": NUMBER, "carbon_g_per_kwh": nullable(NUMBER)}),
    "ChargingPlan": obj({
        "plan_version": VERSION, "created_at": TIME, "expires_at": TIME, "depot_limit_kw": NUMBER,
        "total_scheduled_kwh": NUMBER, "total_shortfall_kwh": NUMBER,
        "shortfall_details": KWH_BY_VEHICLE, "reserved_from_versions": array(INTEGER),
        "stations": array(obj({"station_id": TEXT, "scheduled_kwh": NUMBER,
                               "shortfall_kwh": NUMBER, "allocations": array(ref("Allocation"))}))}),
    "StationPlan": obj({
        "plan_version": VERSION, "station_id": TEXT, "created_at": TIME, "expires_at": TIME,
        "is_expired": BOOLEAN, "acknowledged_at": nullable(TIME), "scheduled_kwh": NUMBER,
        "shortfall_kwh": NUMBER, "allocations": array(ref("Allocation"))}),
    "SessionEventRequest": body(
        {"session_id": UUID, "event_id": UUID,
         "event_type": {"type": "string", "enum": ["START", "STOP"]}, "vehicle_id": VERSION,
         "meter_kwh": AMOUNT, "occurred_at": TIME, "plan_version": nullable(VERSION),
         "station_id": {"type": "string", "description": "Verilirse token'daki istasyonla aynı olmalı"}},
        ("session_id", "event_id", "event_type", "vehicle_id", "meter_kwh", "occurred_at"),
        {"session_id": "7f0c2f0e-5d0b-4c0e-9d53-0d7f2f3c1a01",
         "event_id": "7f0c2f0e-5d0b-4c0e-9d53-0d7f2f3c1a02", "event_type": "START",
         "vehicle_id": 1, "meter_kwh": 100, "occurred_at": "2027-01-10T18:00:00+03:00"}),
    "Session": obj(SESSION_FIELDS),
    "SessionEvent": obj({"event_id": UUID, "event_type": TEXT, "meter_kwh": NUMBER,
                         "occurred_at": TIME, "received_at": TIME, "retry_count": INTEGER}),
    "SessionDetail": obj({**SESSION_FIELDS, "events": array(ref("SessionEvent"))}),
    "SessionEventResult": obj({"session": ref("Session"), "event_id": UUID,
                               "retry_count": INTEGER, "duplicate": BOOLEAN}),
    "PlanSummary": obj({"energy_kwh": NUMBER, "emissions_kg_co2e": nullable(NUMBER),
                        "shortfall_kwh": NUMBER, "unmet_vehicle_kwh": KWH_BY_VEHICLE}),
    "CarbonReport": obj({
        "plan_version": VERSION, "immediate": ref("PlanSummary"), "smart": ref("PlanSummary"),
        "comparable": BOOLEAN,
        "issues": array({"type": "string", "enum": ["energy_shortfall", "missing_carbon_intensity"]}),
        "savings_kg_co2e": nullable(NUMBER)}),
    "Statistics": obj({"total_kwh": NUMBER, "active_sessions": INTEGER, "pending_sessions": INTEGER,
                       "closed_sessions": INTEGER, "retries": INTEGER}),
}

ERRORS = {
    400: "Geçersiz istek", 401: "Token yok, geçersiz veya süresi dolmuş",
    403: "Rol veya kayıt için yetki yok", 404: "Kayıt bulunamadı",
    409: "Mevcut kayıt veya durumla çakışma",
}


def path_id(name, schema):
    return {"name": name, "in": "path", "required": True, "schema": schema}


def query(name, schema, description):
    return {"name": name, "in": "query", "required": False, "schema": schema,
            "description": description}


USER_ID, STATION_ID = path_id("id", VERSION), path_id("id", TEXT)
VEHICLE_ID, SESSION_ID = path_id("id", VERSION), path_id("id", UUID)

# numara, metot, yol, etiket, özet, roller, gövde, {başarı: şema}, hatalar, parametreler
ENDPOINTS = (
    (1, "post", "/api/auth/register", "Auth", "Admin olmayan kullanıcı kaydet", None,
     "RegisterRequest", {201: ref("User")}, (400, 403, 409), ()),
    (2, "post", "/api/auth/login", "Auth", "Kimliği doğrula ve JWT ver", None,
     "LoginRequest", {200: ref("Token")}, (401,), ()),
    (3, "get", "/api/users", "Users", "Kullanıcıları listele", ADMIN,
     None, {200: array(ref("User"))}, (), ()),
    (4, "get", "/api/users/{id}", "Users", "Kullanıcı profilini oku", EVERYONE,
     None, {200: ref("User")}, (404,), (USER_ID,)),
    (5, "put", "/api/users/{id}", "Users", "Ad veya parolayı güncelle", EVERYONE,
     "UserUpdate", {200: ref("User")}, (400, 404), (USER_ID,)),
    (6, "post", "/api/stations", "Stations", "İstasyonu ve nominal gücünü kaydet", ADMIN,
     "StationCreate", {201: ref("Station")}, (400, 409), ()),
    (7, "get", "/api/stations", "Stations", "İstasyon durumlarını ve güç limitlerini listele",
     MANAGERS, None, {200: array(ref("Station"))}, (), ()),
    (8, "put", "/api/stations/{id}", "Stations", "İstasyon durumunu veya gücünü güncelle", ADMIN,
     "StationUpdate", {200: ref("Station")}, (400, 404), (STATION_ID,)),
    (9, "post", "/api/vehicles", "Vehicles", "Araç, müsaitlik ve enerji ihtiyacı ekle", MANAGERS,
     "VehicleCreate", {201: ref("Vehicle")}, (400, 404, 409), ()),
    (10, "get", "/api/vehicles", "Vehicles", "Araçları ve enerji taleplerini listele", MANAGERS,
     None, {200: array(ref("Vehicle"))}, (400,),
     (query("include_archived", {"type": "boolean", "default": False}, "Arşivli araçları da göster"),)),
    (11, "post", "/api/carbon-intensity", "Carbon", "Karbon yoğunluğu dönemlerini içe aktar",
     MANAGERS, "CarbonImport", {201: ref("CarbonImportResult")}, (400, 409), ()),
    (12, "post", "/api/schedules/generate", "Schedules", "Sürümlü yeni plan üret ve yayımla",
     MANAGERS, "ScheduleRequest", {201: ref("ChargingPlan")}, (400, 409), ()),
    (13, "get", "/api/schedules/{station_id}", "Schedules",
     "Güncel planı oku. İstasyonun kendi isteği planı onaylar", EVERYONE,
     None, {200: ref("StationPlan")}, (404,), (path_id("station_id", TEXT),)),
    (14, "post", "/api/sessions/events", "Sessions", "START ve STOP olaylarını eşleştir", "station",
     "SessionEventRequest", {201: ref("SessionEventResult"), 200: ref("SessionEventResult")},
     (400, 404, 409), ()),
    (15, "get", "/api/reports/carbon", "Reports", "Hemen ve akıllı şarjı karşılaştır", MANAGERS,
     None, {200: ref("CarbonReport")}, (400, 404, 409),
     (query("plan_version", VERSION, "Boşsa en son plan"),)),
    (16, "get", "/api/statistics", "Reports", "kWh, oturum ve tekrar sayılarını göster", MANAGERS,
     None, {200: ref("Statistics")}, (400,), (query("station_id", TEXT, "Tek istasyonla sınırla"),)),
    (17, "get", "/api/depot", "Depot", "Depo güç limitini oku", MANAGERS,
     None, {200: ref("Depot")}, (404,), ()),
    (18, "put", "/api/depot", "Depot", "Depo güç limitini ayarla", ADMIN,
     "DepotUpdate", {200: ref("Depot")}, (400,), ()),
    (19, "put", "/api/vehicles/{id}", "Vehicles", "Araç ihtiyacını veya kalkış saatini güncelle",
     MANAGERS, "VehicleUpdate", {200: ref("Vehicle")}, (400, 404, 409), (VEHICLE_ID,)),
    (20, "delete", "/api/vehicles/{id}", "Vehicles", "Aracı arşivle, geçmişini koru", MANAGERS,
     None, {204: None}, (404,), (VEHICLE_ID,)),
    (21, "get", "/api/sessions", "Sessions", "Oturumları listele", EVERYONE,
     None, {200: array(ref("Session"))}, (), ()),
    (22, "get", "/api/sessions/{id}", "Sessions", "Sayaç ölçümlerini ve olay kimliklerini incele",
     EVERYONE, None, {200: ref("SessionDetail")}, (404,), (SESSION_ID,)),
    (23, "get", "/api/schedules/history", "Schedules", "Plan geçmişini listele", EVERYONE,
     None, {200: array(ref("StationPlan"))}, (400,),
     (query("station_id", TEXT, "Tek istasyonla sınırla"),
      query("plan_version", VERSION, "Tek sürümle sınırla"))),
)

SUCCESS = {200: "Başarılı", 201: "Oluşturuldu", 204: "Arşivlendi, içerik yok"}


def json_content(schema):
    return {"application/json": {"schema": schema}}


def operation(number, method, path, tag, summary, roles, request, success, errors, parameters):
    owner = next(name for name, numbers in OWNERS.items() if number in numbers)
    responses = {}
    for code, schema in success.items():
        responses[str(code)] = {"description": SUCCESS[code]}
        if schema:
            responses[str(code)]["content"] = json_content(schema)
    for code in sorted({*errors, *((401, 403) if roles else ())}):
        responses[str(code)] = {"description": ERRORS[code], "content": json_content(ref("Error"))}
    result = {
        "tags": [tag],
        "summary": f"#{number} · {summary}",
        "description": f"**Sorumlu:** {owner}  \n**İzinli roller:** {roles or 'herkese açık'}",
        "operationId": f"{method}_" + path.removeprefix("/api/").translate(
            str.maketrans({"/": "_", "-": "_", "{": None, "}": None})),
        "security": [{"BearerAuth": []}] if roles else [],
        "responses": responses,
    }
    if parameters:
        result["parameters"] = list(parameters)
    if request:
        # Plan üretiminde gövde isteğe bağlıdır.
        result["requestBody"] = {"required": request != "ScheduleRequest",
                                 "content": json_content(ref(request))}
    return result


def build_spec() -> dict:
    paths = {}
    for endpoint in ENDPOINTS:
        _, method, path = endpoint[:3]
        paths.setdefault(path, {})[method] = operation(*endpoint)
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "GridSync EV API",
            "version": "1.0.0",
            "description": "Karbon duyarlı filo şarjı ve oturum mutabakatı. Korumalı uçlar için "
                           "`POST /api/auth/login` yanıtındaki `access_token` değerini "
                           "**Authorize** alanına yapıştırın. Zamanlar saat dilimli ISO 8601 olmalıdır.",
        },
        "servers": [{"url": "/"}],
        "tags": [{"name": name} for name in dict.fromkeys(row[3] for row in ENDPOINTS)],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
            },
            "schemas": SCHEMAS,
        },
    }


# Sürüm sabit. integrity, CDN dosyası değişirse tarayıcının onu çalıştırmasını engeller.
SWAGGER_PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>GridSync EV API</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui.css"
        integrity="sha256-QBcPDuhZ0X+SExunBzKaiKBw5PZodNETZemnfSMvYRc=" crossorigin="anonymous">
</head>
<body>
  <div id="swagger-ui"></div>
  <noscript>Swagger UI için JavaScript gerekir. Belge: <a href="/api/openapi.json">/api/openapi.json</a></noscript>
  <script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"
          integrity="sha256-wuSp7wgUSDn/R8FCAgY+z+TlnnCk5xVKJr1Q2IDIi6E=" crossorigin="anonymous"></script>
  <script>
    SwaggerUIBundle({ url: "/api/openapi.json", dom_id: "#swagger-ui", deepLinking: true });
  </script>
</body>
</html>
"""


@docs_bp.get("/openapi.json")
def openapi():
    return jsonify(build_spec())


@docs_bp.get("/docs")
def swagger_ui():
    return Response(SWAGGER_PAGE, mimetype="text/html")
