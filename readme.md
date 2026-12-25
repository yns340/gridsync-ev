# GridSync EV — Carbon-Aware Distributed EV Fleet Charging & Reconciliation API

**Ders:** CENG 465 Distributed Computing\
**Tür:** RESTful Web Service (Flask + PostgreSQL, yerel testlerde SQLite)\
**Ekip:** Yunus Recepoğlu (`23118080019`) & Kerem Kapısız (`22118080009`)

GridSync EV, elektrikli araç filolarının şarj oturumlarını bağlantı kesildiğinde de doğru kaydetmek ve depo güç limitine göre düşük karbonlu şarj saatleri önermek için geliştirilen bir REST API'dir.

## İlerleme ve görev paylaşımı

**25 Aralık 2026 · `feature/kerem`** — Bu daldaki kodda Kerem’in ilk üç aşaması ve Yunus’un ilk aşaması tamamlandı. Sırada Kerem için raporlama, Yunus için kullanıcılar, depo limiti ve karbon verisi var.

### Kerem Kapısız (`22118080009`) — PostgreSQL, istasyonlar, araçlar ve oturumlar

Proje önerisindeki API numaraları 6–10, 14–16 ve 19–22.

- [x] **Aşama 1 — PostgreSQL bağlantısı ve şema.** Flask, Supabase PostgreSQL’e bağlandı. `gridsync` şemasında `stations`, `vehicles`, `sessions` ve `session_events` oluşturuldu. Benzersiz `event_id` kısıtı aynı olayın ikinci kez kaydedilmesini engelliyor.
- [x] **Aşama 2 — İstasyon ve araç yönetimi.** Yedi API uç noktasıyla istasyon gücü ve durumu, araç ataması, enerji ihtiyacı ve kalkış saati yönetiliyor. Araç silindiğinde eski oturumlar korunuyor.
- [x] **Aşama 3 — Şarj olaylarının eşleştirilmesi.** İstasyon olay gönderebiliyor, kendi oturumlarını listeleyip ayrıntılarını görebiliyor. `STOP` önce gelirse kayıt bekliyor. Aynı olay tekrar geldiğinde yalnızca tekrar sayısı artıyor.
- [ ] **Aşama 4 — Raporlama ve istatistikler.** `GET /api/reports/carbon` ile hemen şarj ve akıllı plan karşılaştırılacak. `GET /api/statistics` tüketimi, aktif oturumları ve tekrarları gösterecek.
- [ ] **Aşama 5 — Entegrasyon ve kurtarma testleri.** İstasyon simülatörüyle bağlantı kaybı, kaybolan yanıtlar, eşzamanlı istekler ve yeniden gönderim uçtan uca sınanacak.

### Yunus Recepoğlu (`23118080019`) — Kimlik doğrulama, depo, karbon verisi ve planlayıcı

Proje önerisindeki API numaraları 1–5, 11–13, 17–18 ve 23.

- [x] **Aşama 1 — Flask, JWT ve rol denetimi.** `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` ve `GET /api/health` hazır. Kerem’in eklediği uçlar da mevcut `@role_required` denetimini kullanıyor.
- [ ] **Aşama 2 — Kullanıcılar, depo limiti ve karbon verisi.** `GET /api/users`, `GET/PUT /api/users/{id}`, `GET/PUT /api/depot` ve `POST /api/carbon-intensity` geliştirilecek.
- [ ] **Aşama 3 — Karbon duyarlı planlayıcı ve sürüm takibi.** `POST /api/schedules/generate`, `GET /api/schedules/{station_id}` ve `GET /api/schedules/history` ile plan üretimi, geçerlilik süresi ve geçmiş sürümler yönetilecek.
- [ ] **Aşama 4 — Kesinti simülasyonu ve eski planın reddi.** Kalkış saati değiştiğinde istasyonun bağlantı sonrası eski sürümü reddedip güncel planı alması sınanacak.
- [ ] **Aşama 5 — Entegrasyon ve dokümantasyon.** Planlayıcının PostgreSQL entegrasyonu, uçtan uca testler ve OpenAPI/Swagger dokümantasyonu tamamlanacak.

### Yunus için devir notu

**İlk kontrol.** [Kurulum ve testler](#hızlı-kurulum-ve-yerel-testler) bölümündeki 23 testin tamamı geçti. Testler bellekte SQLite kullanır. Supabase bağlantısı gerekmez. İstasyon, araç ve oturum işlemlerini sağlayan 10 API uç noktası ayrıca geçici PostgreSQL tablolarında sınandı. Başlangıç ve bitiş birer kez tekrarlandığında sonuç iki olay, iki tekrar ve **18 kWh** oldu.

**Ortak veritabanı.** Kendi `gridsync_yunus` rolünle [bağlantı adımlarını](#supabase-postgresql-bağlantısı) bir kez uygula. Kerem’in dört tablosu hazır. Plan tablolarından `stations.id` veya `vehicles.id` alanına dış anahtar tanımlayacaksan Kerem’le [PostgreSQL `REFERENCES` yetkisini](https://www.postgresql.org/docs/current/ddl-priv.html) kontrol et. [İzin betiği](sql/gridsync_access.sql) bu yetkiyi vermiyor.

**Kodda nereden başlamalı?** [Modeller](models.py) planlayıcının kullanacağı verileri, [oturum servisi](services/session_service.py) ise sürüm kontrolünü ve sayaç okumalarının nasıl eşleştirildiğini gösteriyor.

| Planlayıcı için hazır veri | Nasıl kullanılacak? |
|---|---|
| `Station.id`, `status`, `rated_power_kw` | İstasyon kimliği metindir. Durumu ve kW cinsinden güç sınırını dikkate al. |
| `Vehicle.station_id`, `archived_at` | Arşivli araçları plan dışında bırak. `station_id` boşsa araç henüz bir istasyona atanmamıştır. |
| `Vehicle.available_from`, `departure_time`, `required_energy_kwh` | Araç için UTC zaman aralığını ve gereken enerjiyi kWh cinsinden al. |
| `Session.plan_version` | Sürüm isteğe bağlıdır. Aynı oturumdaki iki olayda eşleşmesi denetlenir. Yayımlanmış planla eşleştirme henüz yapılmıyor. |

**Kerem’in karbon raporu için birlikte netleştirilecek konu.** Her iki planı aynı araç talepleri ve güç limitleriyle karşılaştırabilmek için plan sürümü bazında hangi verileri saklayacağımızı belirleyelim. Her zaman aralığında planlanan kWh, karbon yoğunluğu ve birimi, planın geçerlilik süresi (`expires_at`) ve karşılanamayan enerji (`shortfall`) gerekli. Kapanmış oturumların sayaç farkı gerçek tüketimi gösterir. Emisyon tahminini ise planın zaman aralıkları üzerinden hesaplayacağız.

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

## Hızlı kurulum ve yerel testler

Adımları proje kökünde uygula. İki seçenek de bağımlılıkları kurar ve ortak veritabanına bağlanmadan testleri çalıştırır.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**macOS veya Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

---

## Supabase PostgreSQL bağlantısı

İstemciler Flask REST API'sine istek gönderir. Veritabanına Flask, SQLAlchemy üzerinden bağlanır. Supabase Data API ve Supabase Auth anahtarı gerekmez.

1. Ortak projede `gridsync` şeması ve `gridsync_kerem`, `gridsync_yunus` rolleri hazır. Yeni bir veritabanı kurulursa her iki role bu şemada `USAGE` ve `CREATE` yetkisi verilmelidir.
2. Yerel `.env` dosyan yoksa `.env.example` dosyasını `.env` adıyla kopyala. Supabase **Connect → Direct → Session pooler** ekranındaki proje kimliğini `PROJECT_REF`, sunucuyu `POOLER_HOST` yerine yaz. Şablondaki rolü kendi rolünle değiştir. Yunus için ilk bağlantı satırı aşağıdaki gibidir.

   ```env
   DATABASE_URL=postgresql+psycopg2://gridsync_yunus.PROJECT_REF@POOLER_HOST:5432/postgres?sslmode=verify-full
   ```

3. Her geliştirici `python setup_db.py` komutunu bir kez çalıştırır ve kendi rol parolasını terminale girer. Windows PowerShell'de sanal ortamı etkinleştirmeden de çalıştırabilirsiniz.

   ```powershell
   .\.venv\Scripts\python.exe .\setup_db.py
   ```

   Betik Supabase kök sertifikasını indirip doğrular ve TLS ile bağlanır. Kendi rolünüzün `gridsync` şemasında oluşturduğu mevcut ve gelecekteki tablolar için diğer role okuma, ekleme, güncelleme ve satır silme yetkisi, sıra üreteçleri için kullanım yetkisi verir. Tablo sahipliği korunur. Betiği tekrar çalıştırabilirsiniz.

4. Bağlantı bilgisi parolayla birlikte yerel `.env` dosyasına kaydedilir. Boşsa `JWT_SECRET_KEY` üretilir. `.env` şifrelenmez. Bu dosyayı paylaşmayın ve Git'e eklemeyin. İki geliştiricinin yerel JWT anahtarları farklıysa her sunucuda ayrı giriş yapın.

### Uygulamayı başlatma

`DATABASE_URL` tanımlı değilse uygulama yerel SQLite kullanır. PostgreSQL'de ORM sorguları `gridsync` şemasını kullanır. Ham SQL yazarken tablo adını `gridsync.stations` gibi şemayla belirtin.

`setup_db.py` bağlantıyı ve izinleri hazırlar. `app.py` yüklendiğinde eksik tablolar ve yönetici yoksa varsayılan yönetici hesabı oluşturulur. `users` henüz yoksa ve sahibi Yunus olacaksa ilk başlatmayı Yunus kendi rolüyle yapmalıdır. Mevcut tabloların sahipliği değişmez. Ortak kullanımdan önce `app.py` içindeki varsayılan yönetici parolasını değiştirin.

Windows PowerShell'de `.\.venv\Scripts\python.exe .\app.py`, macOS veya Linux'ta etkin sanal ortamda `PORT=5001 python app.py` çalıştırın. Sunucuyu `GET /api/health` ile kontrol edebilirsiniz.

### Aşama 1 kontrolleri

Supabase üzerinde bir işlem içinde önce bitiş, sonra başlangıç sayaç verileri kaydedildi. Oturum `PENDING` durumundan `CLOSED` durumuna geçti. Veritabanı aynı `event_id` ile ikinci satırı reddetti ve deneme verileri geri alındı. Aşama 3'teki API aynı içerikle tekrar gelen bir olayı tanıyıp `200` döndürür.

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
