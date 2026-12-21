# GridSync EV — Carbon-Aware Distributed EV Fleet Charging & Reconciliation API

**Ders:** CENG 465 Distributed Computing\
**Tür:** RESTful Web Service (Flask + PostgreSQL / SQLite)\
**Ekip:** Yunus Recepoğlu (`23118080019`) & Kerem Kapısız (`22118080009`)

GridSync EV, elektrikli araç filolarını yöneten depolar için geliştirilen; **karbon duyarlı şarj planlaması (plan versioning)** ve **kesintiye dayanıklı şarj oturumu mutabakatı (idempotent event handling)** sağlayan bir REST API'dir.

---

## Mevcut Proje Yapısı ve Dosyaların Görevleri

```text
gridsync_ev/
├── app.py                  # Flask uygulamasını başlatır, Blueprint'leri ve JWT hata yakalayıcılarını kaydeder, DB tablolarını oluşturur ve varsayılan admin hesabını ekler.
├── config.py               # .env dosyasından DATABASE_URL, JWT_SECRET_KEY ve token süresini okur.
├── extensions.py           # SQLAlchemy (db) ve JWTManager (jwt) nesnelerini tek merkezde tanımlar (döngüsel import'u önler).
├── models.py               # Veritabanı tablolarını (şu an sadece User modeli) tanımlar.
├── auth_utils.py           # @role_required(...) yetki kontrol decorator'ını ve token'dan kullanıcı bilgisi okuyan yardımcı fonksiyonu içerir.
├── routes/
│   ├── __init__.py         # routes klasörünü Python paketi olarak tanımlar.
│   └── auth_routes.py      # /api/auth/register, /api/auth/login ve /api/auth/me endpoint'lerini yönetir.
├── .env.example            # Gerekli ortam değişkenlerinin şablonudur (kopyalanıp .env yapılır).
├── .gitignore              # .venv, .env, *.db ve __pycache__ dosyalarının Git'e gitmesini engeller.
└── requirements.txt        # Projede kullanılan Python kütüphanelerini listeler.
```

---

## Hızlı Kurulum ve Çalıştırma

```bash
# 1. Sanal ortamı oluştur ve aktif et
python3 -m venv .venv
source .venv/bin/activate

# 2. Bağımlılıkları yükle
pip install -r requirements.txt

# 3. Ortam değişkenlerini ayarla
cp .env.example .env
# .env içindeki JWT_SECRET_KEY değerini rastgele uzun bir anahtarla değiştir.

# 4. Uygulamayı başlat (macOS'ta 5000 portu AirPlay tarafından kullanılıyorsa 5001 kullan)
PORT=5001 python3 app.py
```

*Varsayılan Admin Hesabı (ilk açılışta otomatik oluşur):* `admin@gridsync.local` / `Admin123!`

---

## Geliştirme Aşamaları ve İlerleme Durumu

### Yunus Recepoğlu (`23118080019`) — Auth, Depot, Carbon & Scheduler

* **Sorumlu Endpoint'ler:** `1-5`, `11-13`, `17-18`, `23`


* \[x\] **AŞAMA 1 — Çekirdek Altyapı, Auth & RBAC:** Flask kurulumu, SQLite/PostgreSQL uyumlu yapı, `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`, `GET /api/health` ve `@role_required` decorator'ı. ✅
* \[ \] **AŞAMA 2 — Kullanıcılar, Depo Limiti ve Karbon Verisi:** `GET/PUT /api/users`, `GET/PUT /api/depot`, `POST /api/carbon-intensity`.
* \[ \] **AŞAMA 3 — Karbon Duyarlı Zamanlayıcı (Scheduler & Versioning):** `POST /api/schedules/generate`, `GET /api/schedules/{station_id}`, `GET /api/schedules/history` (`plan_version`, `expires_at`, `shortfall`).
* \[ \] **AŞAMA 4 — Kesinti Simülasyonu ve Eski Plan Reddi:** Kalkış saati değişimi sonrası istasyonun eski sürümü reddedip güncel planı çekmesinin test edilmesi.
* \[ \] **AŞAMA 5 — Entegrasyon ve Dokümantasyon:** PostgreSQL entegrasyonu, uçtan uca test ve OpenAPI/Swagger.

---

### Kerem Kapısız (`22118080009`) — PostgreSQL, CRUD, Sessions & Reporting

* **Sorumlu Endpoint'ler:** `6-10`, `14-16`, `19-22`


* \[ \] **AŞAMA 1 — PostgreSQL Şeması ve Bağlantısı:** Mevcut yapıya PostgreSQL bağlantısının eklenmesi; `stations`, `vehicles`, `sessions`, `session_events` (unique `event_id` kısıtıyla) tablolarının `models.py` içine tanımlanması.
* \[ \] **AŞAMA 2 — İstasyon ve Araç CRUD Servisleri:** `POST/GET/PUT /api/stations`, `POST/GET/PUT/DELETE /api/vehicles` (arşivleme dahil).
* \[ \] **AŞAMA 3 — Idempotent Session Event Yönetimi:** `POST /api/sessions/events`, `GET /api/sessions`, `GET /api/sessions/{id}` (sırasız gelen `START`/`STOP` eşleştirme ve tekrar eden `event_id` engelleme).
* \[ \] **AŞAMA 4 — Raporlama ve İstatistikler:** `GET /api/reports/carbon` (anlık vs. akıllı şarj karşılaştırması), `GET /api/statistics`.
* \[ \] **AŞAMA 5 — Entegrasyon ve Kurtarma Testleri:** Kesinti sonrası tekrar/sırasız gönderim testleri ve dokümantasyon.

---

## Kerem İçin Hızlı Başlangıç (Şu An Ne Yapmalısın?)

Mevcut kod tabanı **Aşama 1** ile hazır durumda. Kendi geliştirmeni doğrudan bu projenin üzerine ekleyebilirsin:

1. **PostgreSQL Bağlantısını Aktif Et:**
   * `requirements.txt` dosyasındaki `# psycopg2-binary>=2.9.10` satırının başındaki `#` işaretini kaldır ve `pip install -r requirements.txt` çalıştır.
   * Kendi `.env` dosyanı oluşturup `DATABASE_URL` değerini yerel PostgreSQL bilgilerinle güncelle:

     ```env
     DATABASE_URL=postgresql+psycopg2://kullanici:sifre@localhost:5432/gridsync
     ```
   * `config.py` bu değişkeni otomatik okur; kodda başka bağlantı değişikliği yapmana gerek yoktur.
2. **Modelleri Ekle:** `models.py` içindeki `User` modelinin altına `Station`, `Vehicle`, `Session` ve `SessionEvent` (`event_id` alanı `unique=True` olacak şekilde) modellerini ekle.
3. **Route'ları Ekle:** `routes/` klasörü altına `station_routes.py`, `vehicle_routes.py`, `session_routes.py` gibi kendi blueprint dosyalarını aç ve `app.py` içinde `app.register_blueprint(...)` ile kaydet.
4. **Yetkilendirme:** Endpoint'lerini korumak için `from auth_utils import role_required` yazıp `@role_required("admin", "fleet_manager")` şeklinde hazır decorator'ı kullanabilirsin.