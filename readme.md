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
├── setup_db.py             # Geliştiricinin Supabase bağlantısını doğrular, rol izinlerini ve yerel .env dosyasını hazırlar.
├── sql/gridsync_access.sql # İki geliştiricinin gridsync tablolarında karşılıklı veri erişimini düzenler.
├── extensions.py           # SQLAlchemy (db) ve JWTManager (jwt) nesnelerini tek merkezde tanımlar (döngüsel import'u önler).
├── models.py               # User, Station, Vehicle, Session ve SessionEvent modellerini tanımlar.
├── tests/test_stage1.py    # Bağlantı ayarlarını ve veri kısıtlarını ortak veritabanına bağlanmadan sınar.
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

# 3. İlk kurulumda alttaki Supabase bölümünü izle.
# .env dosyan yoksa şablonu kopyala, rol ve adresi düzenle.
test -f .env || cp .env.example .env
python3 setup_db.py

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


* \[x\] **AŞAMA 1 — PostgreSQL Şeması ve Bağlantısı:** Supabase PostgreSQL bağlantısı doğrulandı. `models.py` içindeki `stations`, `vehicles`, `sessions` ve `session_events` tabloları `gridsync` şemasında oluşturuldu. `event_id` benzersizlik kısıtı test edildi. ✅
* \[ \] **AŞAMA 2 — İstasyon ve Araç CRUD Servisleri:** `POST/GET/PUT /api/stations`, `POST/GET/PUT/DELETE /api/vehicles` (arşivleme dahil).
* \[ \] **AŞAMA 3 — Idempotent Session Event Yönetimi:** `POST /api/sessions/events`, `GET /api/sessions`, `GET /api/sessions/{id}` (sırasız gelen `START`/`STOP` eşleştirme ve tekrar eden `event_id` engelleme).
* \[ \] **AŞAMA 4 — Raporlama ve İstatistikler:** `GET /api/reports/carbon` (anlık vs. akıllı şarj karşılaştırması), `GET /api/statistics`.
* \[ \] **AŞAMA 5 — Entegrasyon ve Kurtarma Testleri:** Kesinti sonrası tekrar/sırasız gönderim testleri ve dokümantasyon.

---

## Supabase PostgreSQL bağlantısı

İstemciler Flask REST API'sine istek gönderir. Veritabanına Flask, SQLAlchemy üzerinden bağlanır. Supabase Data API ve Supabase Auth anahtarı gerekmez.

1. Yönetici bir kez `gridsync` şemasını ve oturum açabilen `gridsync_kerem`, `gridsync_yunus` rollerini hazırlar. Her iki rolün bu şemada `USAGE` ve `CREATE` yetkisi olmalıdır.
2. Her geliştirici kendi bilgisayarında `.env.example` dosyasını `.env` olarak kopyalar. Mevcut `.env` dosyasını koruyun. Supabase **Connect → Direct → Session pooler** ekranından proje kimliğini ve sunucuyu alın. Kendi rolünüzü kullanın. Örneğin Yunus için ilk kurulum satırı şöyledir.

   ```env
   DATABASE_URL=postgresql+psycopg2://gridsync_yunus.PROJECT_REF@POOLER_HOST:5432/postgres?sslmode=verify-full
   ```

3. Her geliştirici `python setup_db.py` komutunu bir kez çalıştırır ve kendi rol parolasını terminale girer. Windows PowerShell'de sanal ortamı etkinleştirmeden de çalıştırabilirsiniz.

   ```powershell
   .\.venv\Scripts\python.exe .\setup_db.py
   ```

   Betik Supabase kök sertifikasını indirip doğrular ve TLS ile bağlanır. Kendi rolünüzün `gridsync` şemasında oluşturduğu mevcut ve gelecekteki tablolar için diğer role okuma, ekleme, güncelleme ve satır silme yetkisi, sıra üreteçleri için kullanım yetkisi verir. Tablo sahipliği korunur. Betiği tekrar çalıştırabilirsiniz.

4. Bağlantı bilgisi parolayla birlikte yerel `.env` dosyasına kaydedilir. Boşsa `JWT_SECRET_KEY` üretilir. `.env` şifrelenmez. Bu dosyayı paylaşmayın ve Git'e eklemeyin. İki geliştiricinin yerel JWT anahtarları farklıysa her sunucuda ayrı giriş yapın.

PostgreSQL'de ORM sorguları `gridsync` şemasını kullanır. Ham SQL yazarken tablo adını `gridsync.stations` gibi şemayla belirtin. `users` tablosunun sahibi Yunus olacaksa ilk uygulama açılışını kendi bağlantı ayarlarıyla Yunus yapmalıdır. `app.py` eksik tabloları ve admin yoksa varsayılan admini otomatik oluşturur. Ortak veritabanını kullanıma açmadan önce varsayılan yönetici parolasını değiştirin.

### Aşama 1 kontrolleri

Sanal ortam etkinken `python -m unittest discover -s tests -v` komutuyla yerel testleri çalıştırın. Testlerde geçici dosyalar ve bellekte SQLite kullanılır.

Supabase üzerinde bir işlem içinde önce duruş, sonra başlangıç sayaç verileri kaydedildi. Oturum `PENDING` durumundan `CLOSED` durumuna geçti. Aynı `event_id` ile ikinci kayıt reddedildi ve deneme verileri geri alındı. Gelen iletileri oturumlarla eşleştirecek API, Aşama 3 kapsamındadır.

## Kerem için geliştirme notları

1. **Route'ları Ekle:** `routes/` klasörü altına `station_routes.py`, `vehicle_routes.py`, `session_routes.py` gibi kendi blueprint dosyalarını aç ve `app.py` içinde `app.register_blueprint(...)` ile kaydet.
2. **Yetkilendirme:** Endpoint'lerini korumak için `from auth_utils import role_required` yazıp `@role_required("admin", "fleet_manager")` şeklinde hazır decorator'ı kullanabilirsin.
