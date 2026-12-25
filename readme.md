# GridSync EV — Carbon-Aware Distributed EV Fleet Charging & Reconciliation API

**Ders:** CENG 465 Distributed Computing\
**Tür:** RESTful Web Service (Flask + PostgreSQL)\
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
├── extensions.pyi          # Editöre SQLAlchemy'nin otomatik oluşturduğu model kurucularının tipini bildirir.
├── models.py               # User, Station, Vehicle, Session ve SessionEvent modellerini tanımlar.
├── tests/test_stage1.py    # Bağlantı ayarlarını ve veri kısıtlarını ortak veritabanına bağlanmadan sınar.
├── tests/test_stage2.py    # JWT yetkilerini, istasyonları, araçları ve arşivlemeyi sınar.
├── tests/test_stage3.py    # Tekrarları, sırasız olayları ve istasyonlar arası erişimi sınar.
├── services/session_service.py  # Sayaç olaylarını oturumla eşleştirir ve çakışmaları denetler.
├── auth_utils.py           # @role_required(...) yetki kontrol decorator'ını ve token'dan kullanıcı bilgisi okuyan yardımcı fonksiyonu içerir.
├── routes/
│   ├── auth_routes.py      # /api/auth/register, /api/auth/login ve /api/auth/me endpoint'lerini yönetir.
│   ├── station_routes.py   # İstasyon kaydı, listeleme, güç ve durum güncellemeleri.
│   ├── vehicle_routes.py   # Araç kaydı, atama, listeleme, güncelleme ve arşivleme.
│   ├── session_routes.py   # Olay gönderimi, oturum listesi ve ayrıntıları.
│   └── fleet_common.py     # Ortak istek doğrulama, hata yanıtları ve kayıt işlemleri.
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


- [x] **Aşama 1 — PostgreSQL bağlantısı ve şema.** Flask, Supabase PostgreSQL’e bağlandı. `gridsync` şemasında `stations`, `vehicles`, `sessions` ve `session_events` oluşturuldu. Benzersiz `event_id` kısıtı aynı olayın ikinci kez kaydedilmesini engelliyor.
- [x] **Aşama 2 — İstasyon ve araç yönetimi.** Yedi API uç noktasıyla istasyon gücü ve durumu, araç ataması, enerji ihtiyacı ve kalkış saati yönetiliyor. Araç silindiğinde eski oturumlar korunuyor.
- [x] **Aşama 3 — Şarj olaylarının eşleştirilmesi.** İstasyon olay gönderebiliyor, kendi oturumlarını listeleyip ayrıntılarını görebiliyor. `STOP` önce gelirse kayıt bekliyor. Aynı olay tekrar geldiğinde yalnızca tekrar sayısı artıyor.
- [ ] **Aşama 4 — Raporlama ve istatistikler.** `GET /api/reports/carbon` ile hemen şarj ve akıllı plan karşılaştırılacak. `GET /api/statistics` tüketimi, aktif oturumları ve tekrarları gösterecek.
- [ ] **Aşama 5 — Entegrasyon ve kurtarma testleri.** İstasyon simülatörüyle bağlantı kaybı, kaybolan yanıtlar, eşzamanlı istekler ve yeniden gönderim uçtan uca sınanacak.

#### Kerem’in son durumu · 25 Aralık 2026

**Aşama 3 tamamlandı.** Bu daldaki 10 istasyon, araç ve oturum uç noktasında mevcut JWT ve rol denetimini kullandım. Geçici PostgreSQL tablolarında `START` ve `STOP` olaylarını birer kez tekrar gönderdiğimde iki ölçüm ve iki tekrar kaydedildi. Tüketim 18 kWh olarak kaldı.

**Entegrasyon için hazırladıklarım**

- [Modellerde](models.py) `Station.id` ve `Vehicle.station_id` metin tipinde. İstasyon gücü `rated_power_kw`, araç ihtiyacı `required_energy_kwh` alanında tutuluyor. `available_from` ve `departure_time` UTC kullanıyor. Arşivli araçlar `archived_at` ile ayırt ediliyor.
- [Oturum servisinde](services/session_service.py) `plan_version` isteğe bağlı. Aynı oturumun başlangıç ve bitişinde sürümün eşleşmesini kontrol ediyorum. Yayımlanmış bir planla eşleştirme henüz yapılmıyor.
- `gridsync` şemasında dört tablom hazır. [İzin betiği](sql/gridsync_access.sql) iki geliştiriciye karşılıklı veri erişimi sağlıyor. Bu tablolara dış anahtar ekleneceğinde ilgili sütunların [`REFERENCES` yetkisini](https://www.postgresql.org/docs/current/ddl-priv.html) ayrıca kontrol edeceğim.

**Sıradaki işim Aşama 4.** İstatistikler için kapanmış oturumların sayaç farklarını kullanacağım. Karbon raporunda aynı araç taleplerini karşılaştırabilmek için plan sürümü, zaman aralığı başına planlanan kWh, karbon yoğunluğu ve birimi ile enerji açığının nasıl tutulacağını birlikte netleştirmemiz gerekiyor.

---

## Supabase PostgreSQL bağlantısı

İstemciler Flask REST API'sine istek gönderir. Flask, SQLAlchemy ve psycopg2 aracılığıyla Supabase'deki PostgreSQL veritabanına bağlanır. Uygulama geçerli bir PostgreSQL `DATABASE_URL` ayarı ister. Adres eksikse veya SQLite gösteriyorsa açılışta hata verir. Supabase Data API ve Supabase Auth anahtarı gerekmez.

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

Sanal ortam etkinken `python -m unittest discover -s tests -v` komutuyla yerel testleri çalıştırın. Bu testler, ortak verileri etkilememek için geçici dosyalar ve bellekte SQLite kullanır. Uygulamanın çalışma ortamı PostgreSQL'dir.

Supabase üzerinde bir işlem içinde önce duruş, sonra başlangıç sayaç verileri kaydedildi. Oturum `PENDING` durumundan `CLOSED` durumuna geçti. Aynı `event_id` ile ikinci kayıt reddedildi ve deneme verileri geri alındı. Gelen iletileri oturumlarla eşleştirecek API, Aşama 3 kapsamındadır.

## Aşama 2 — İstasyonlar ve araçlar

Her istekte `Authorization: Bearer <access_token>` başlığı kullanılır. JSON gövdesi için `Content-Type: application/json` gönderilir. `station` rolünün aşağıdaki yönetim işlemlerine erişimi yoktur.

| No | İstek | İzin verilen roller | Başarılı sonuç |
|---|---|---|---|
| 6 | `POST /api/stations` | admin | 201, yeni istasyon |
| 7 | `GET /api/stations` | admin, fleet_manager | 200, istasyon listesi |
| 8 | `PUT /api/stations/{id}` | admin | 200, güncel istasyon |
| 9 | `POST /api/vehicles` | admin, fleet_manager | 201, yeni araç |
| 10 | `GET /api/vehicles` | admin, fleet_manager | 200, aktif araç listesi |
| 19 | `PUT /api/vehicles/{id}` | admin, fleet_manager | 200, güncel araç |
| 20 | `DELETE /api/vehicles/{id}` | admin, fleet_manager | 204, boş yanıt |

### Örnek akış

1. Yönetici `POST /api/stations` ile istasyonu kaydeder. Varsayılan durum `ONLINE` olur. Diğer durumlar `OFFLINE` ve `MAINTENANCE` değerleridir. `history` kimliği plan geçmişi adresi için ayrılmıştır.

   ```json
   {"id": "ST-01", "name": "Ankara Depo", "rated_power_kw": 22}
   ```

2. Filo yöneticisi `POST /api/vehicles` ile aracı istasyona atar. `station_id` isteğe bağlıdır. Saat dilimi belirtilir ve yanıtlar UTC olarak döner. Kalkış zamanı başlangıçtan sonra olmalıdır. Güç pozitif olmalıdır. Enerji ihtiyacı sıfır olabilir. Her iki değer en fazla üç ondalık basamak kabul eder.

   ```json
   {
     "plate_number": "06 EV 001",
     "station_id": "ST-01",
     "required_energy_kwh": 18.5,
     "available_from": "2026-12-25T18:00:00+03:00",
     "departure_time": "2026-12-26T07:30:00+03:00"
   }
   ```

3. `PUT` yalnızca gönderilen alanları günceller. Örneğin `PUT /api/stations/ST-01` ile `{"rated_power_kw": 11}` gönderilebilir. Araç atamasını kaldırmak için `PUT /api/vehicles/{id}` ile `{"station_id": null}` gönderilir. Araç kimliği oluşturma yanıtındaki `id` değeridir.
4. `DELETE` ilk çağrıda `archived_at` alanını doldurur. Tekrarında aynı tarih ve oturum geçmişi korunur. Arşivi görmek için `GET /api/vehicles?include_archived=true` kullanılır. Arşivlenmiş araç güncellenemez. Plakalar boşluksuz ve büyük harfle saklanır. Arşivdeki plaka da benzersiz kalır.

PostgreSQL'de güncelleme ve arşivleme, ilgili satırı işlem sonuna kadar `FOR UPDATE` ile kilitler. Geçersiz girdi `400`, eksik veya geçersiz JWT `401`, yetkisiz rol `403`, bulunamayan kayıt `404`, kimlik veya plaka çakışması `409` döndürür.

## Aşama 3 — Şarj olaylarının eşleştirilmesi

| No | İstek | Erişim |
|---|---|---|
| 14 | `POST /api/sessions/events` | Yalnızca `station`. İstasyon kimliği JWT'den alınır. |
| 21 | `GET /api/sessions` | `admin` ve `fleet_manager` tüm oturumları, istasyon kendi oturumlarını görür. |
| 22 | `GET /api/sessions/{id}` | Aynı okuma yetkileri geçerlidir. Yanıt olayları, sayaç değerlerini ve tekrar sayılarını içerir. |

İstasyon çevrimdışıyken de her şarj oturumu için bir `session_id`, her ölçüm için ayrı bir `event_id` üretir. Her ikisi de UUID'dir. Yanıt alınamazsa aynı olay aynı kimlik ve içerikle tekrar gönderilir. Yeni oturumda araç istasyona atanmış olmalıdır. Araç sonradan başka istasyona taşınsa bile önceki oturumu ilk istasyon tamamlar.

### Örnek — STOP önce teslim ediliyor

Aracın kimliğinin `1` olduğunu varsayalım. Aşağıdaki istekleri aynı istasyonun JWT'siyle `POST /api/sessions/events` adresine gönderin.

1. Şarj bitişi önce ulaşır. Sunucu `201` döner ve oturum `PENDING` olur. Aynı isteği tekrar gönderince `200`, `duplicate: true` ve `retry_count: 1` döner.

   ```json
   {
     "session_id": "5534f188-0a6d-400a-b2c6-e3e27b8e1393",
     "event_id": "25e3fc10-c1e5-4bda-94b6-bc0ab579357f",
     "event_type": "STOP",
     "vehicle_id": 1,
     "occurred_at": "2026-12-25T20:00:00+03:00",
     "meter_kwh": 118.125,
     "plan_version": 2
   }
   ```

2. Gecikmiş başlangıç aynı oturuma farklı olay kimliğiyle ulaşır. Sunucu `201` döner. Oturum `CLOSED` olur ve sayaç farkı `118.125 − 100.125 = 18 kWh` olarak hesaplanır.

   ```json
   {
     "session_id": "5534f188-0a6d-400a-b2c6-e3e27b8e1393",
     "event_id": "0aad6847-4305-4812-a083-8e96413b20be",
     "event_type": "START",
     "vehicle_id": 1,
     "occurred_at": "2026-12-25T18:00:00+03:00",
     "meter_kwh": 100.125,
     "plan_version": 2
   }
   ```

`START` önce gelirse oturum `ACTIVE` olur. Her iki ölçüm gelene kadar `energy_kwh` değeri `null` kalır. `plan_version` isteğe bağlıdır ve iki olayda da aynı olmalıdır. Saat dilimi zorunludur. Ölçüm zamanı `occurred_at`, sunucunun teslim alma zamanı `received_at` alanında tutulur.

PostgreSQL aynı araç için gelen işlemleri araç satırını kilitleyerek sıralar. Oturum ve olay tek işlemde kaydedilir. Aynı kimlikle farklı içerik, aynı oturumda aynı tür için ikinci kimlik, azalan sayaç veya başlangıçtan önceki bitiş zamanı `409` döndürür. Böyle bir istekte oturum, olay ve tekrar sayısı değişmez.

### Testler

Üç aşamanın testlerini ortak veritabanına bağlanmadan çalıştırmak için sanal ortamda `python -m unittest discover -s tests -v` komutunu kullanın.
