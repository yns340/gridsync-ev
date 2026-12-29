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
├── models.py               # User, Station, Vehicle, Session, SessionEvent, CarbonReportInput, DepotConfig, CarbonIntensity, ChargingPlan ve StationPlan modellerini tanımlar.
├── tests/test_stage1.py    # Bağlantı ayarlarını ve veri kısıtlarını ortak veritabanına bağlanmadan sınar.
├── tests/test_stage2.py    # JWT yetkilerini, istasyonları, araçları ve arşivlemeyi sınar.
├── tests/test_stage3.py    # Tekrarları, sırasız olayları ve istasyonlar arası erişimi sınar.
├── tests/test_statistics.py     # Oturum, enerji ve tekrar toplamlarını sınar.
├── tests/test_carbon_report.py  # Şarj limitlerini, emisyonları ve enerji açıklarını sınar.
├── tests/test_report_routes.py  # Plan sürümlerini, erişimi ve geri almayı sınar.
├── tests/test_yunus_stage2.py   # Kullanıcı, depo limiti ve karbon verisi uçlarını sınar.
├── tests/test_yunus_stage3.py   # Zamanlayıcıyı, plan sürümlerini, rezervasyonu ve canlı raporu sınar.
├── tests/test_yunus_stage4.py   # İstasyonun plan kabul kurallarını ve kesinti senaryosunu sınar.
├── tests/test_yunus_stage5.py   # OpenAPI belgesini, Swagger sayfasını ve Postman koleksiyonunu sınar.
├── simulator/outage_simulator.py # İstasyon kesintisini ve eski plan reddini uçtan uca gösterir.
├── postman/Yunus.postman_collection.json # Yunus'un 11 endpoint'i ve canlı karbon raporu.
├── postman/yunus.py             # Koleksiyon ve Swagger için geçici tablolu yerel sunucu.
├── services/session_service.py  # Sayaç olaylarını oturumla eşleştirir ve çakışmaları denetler.
├── services/report_service.py   # İstatistikleri sorgular ve sürümlü rapor girdilerini saklar.
├── services/carbon_report.py    # Aynı koşullarda hemen şarjı ve akıllı planı karşılaştırır.
├── services/scheduler_service.py # Karbon duyarlı planı üretir, sürümler ve istasyon onaylarını kaydeder.
├── examples/carbon_plan.json    # Rapor girdilerinin çalıştırılabilir örneği.
├── auth_utils.py           # @role_required(...) yetki kontrol decorator'ını ve token'dan kullanıcı bilgisi okuyan yardımcı fonksiyonu içerir.
├── routes/
│   ├── auth_routes.py      # /api/auth/register, /api/auth/login ve /api/auth/me endpoint'lerini yönetir.
│   ├── user_routes.py      # Kullanıcı listesi, profil okuma ve güncelleme.
│   ├── depot_routes.py     # Depo güç limitini okuma ve ayarlama.
│   ├── carbon_routes.py    # Karbon yoğunluğu verisini içe aktarma.
│   ├── schedule_routes.py  # Plan üretme, güncel planı çekme ve plan geçmişi.
│   ├── docs_routes.py      # /api/openapi.json ve Swagger UI (/api/docs).
│   ├── station_routes.py   # İstasyon kaydı, listeleme, güç ve durum güncellemeleri.
│   ├── vehicle_routes.py   # Araç kaydı, atama, listeleme, güncelleme ve arşivleme.
│   ├── session_routes.py   # Olay gönderimi, oturum listesi ve ayrıntıları.
│   ├── report_routes.py    # İstatistik ve karbon raporu istekleri.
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

## API Endpoint Özeti (23/23)

Tablo önce sorumluya, sonra o kişinin geliştirme aşamasına göre sıralıdır. `#` sütunu proje önerisindeki numaradır. **Kerem 12**, **Yunus 11** endpoint'ten sorumludur. `(kendi)` ifadesi, rolün yalnızca kendi kayıtlarına erişebildiğini gösterir.

| # | Method | Endpoint | Sorumlu (Yunus / Kerem) | İzinli Roller | Ne Yapar? |
|---:|---|---|---|---|---|
| 6 | `POST` | `/api/stations` | **Kerem** · Aşama 2 | admin | İstasyonu ve nominal gücünü kaydeder. |
| 7 | `GET` | `/api/stations` | **Kerem** · Aşama 2 | admin, fleet_manager | İstasyonların durumunu ve güç limitlerini listeler. |
| 8 | `PUT` | `/api/stations/{id}` | **Kerem** · Aşama 2 | admin | İstasyonun adını, durumunu veya gücünü günceller. |
| 9 | `POST` | `/api/vehicles` | **Kerem** · Aşama 2 | admin, fleet_manager | Aracı, müsaitlik aralığını ve enerji ihtiyacını ekler. |
| 10 | `GET` | `/api/vehicles` | **Kerem** · Aşama 2 | admin, fleet_manager | Araçları ve enerji taleplerini listeler. |
| 19 | `PUT` | `/api/vehicles/{id}` | **Kerem** · Aşama 2 | admin, fleet_manager | Araç ihtiyacını, istasyonunu veya kalkış saatini günceller. |
| 20 | `DELETE` | `/api/vehicles/{id}` | **Kerem** · Aşama 2 | admin, fleet_manager | Aracı arşivler, geçmiş oturumlarını korur. |
| 14 | `POST` | `/api/sessions/events` | **Kerem** · Aşama 3 | station | START ve STOP olaylarını tekrar güvenli biçimde oturumla eşleştirir. |
| 21 | `GET` | `/api/sessions` | **Kerem** · Aşama 3 | admin, fleet_manager, station (kendi) | Bekleyen, aktif ve kapalı oturumları listeler. |
| 22 | `GET` | `/api/sessions/{id}` | **Kerem** · Aşama 3 | admin, fleet_manager, station (kendi) | Oturumun sayaç ölçümlerini ve olay kimliklerini gösterir. |
| 15 | `GET` | `/api/reports/carbon` | **Kerem** · Aşama 4 | admin, fleet_manager | Hemen şarj ile akıllı şarjın emisyonlarını karşılaştırır. |
| 16 | `GET` | `/api/statistics` | **Kerem** · Aşama 4 | admin, fleet_manager | Toplam kWh, oturum ve tekrar sayılarını verir. |
| 1 | `POST` | `/api/auth/register` | **Yunus** · Aşama 1 | herkese açık | Admin olmayan kullanıcı kaydeder. |
| 2 | `POST` | `/api/auth/login` | **Yunus** · Aşama 1 | herkese açık | Kimliği doğrular ve imzalı JWT verir. |
| 3 | `GET` | `/api/users` | **Yunus** · Aşama 2 | admin | Tüm kullanıcı hesaplarını listeler. |
| 4 | `GET` | `/api/users/{id}` | **Yunus** · Aşama 2 | admin, fleet_manager (kendi), station (kendi) | Yetkili olunan kullanıcı profilini gösterir. |
| 5 | `PUT` | `/api/users/{id}` | **Yunus** · Aşama 2 | admin, fleet_manager (kendi), station (kendi) | Yalnızca ad ve parolayı günceller. |
| 11 | `POST` | `/api/carbon-intensity` | **Yunus** · Aşama 2 | admin, fleet_manager | Zaman dönemlerine göre karbon yoğunluğunu içe aktarır. |
| 17 | `GET` | `/api/depot` | **Yunus** · Aşama 2 | admin, fleet_manager | Deponun güç limitini gösterir. |
| 18 | `PUT` | `/api/depot` | **Yunus** · Aşama 2 | admin | Deponun güç limitini kW olarak ayarlar. |
| 12 | `POST` | `/api/schedules/generate` | **Yunus** · Aşama 3 | admin, fleet_manager | Karbon duyarlı, sürümlü yeni plan üretir ve yayımlar. |
| 13 | `GET` | `/api/schedules/{station_id}` | **Yunus** · Aşama 3 | admin, fleet_manager, station (kendi) | Güncel planı verir. İstasyonun kendi isteği planı onaylar. |
| 23 | `GET` | `/api/schedules/history` | **Yunus** · Aşama 3 | admin, fleet_manager, station (kendi) | Plan geçmişini istasyon ve sürüme göre listeler. |

---

## Geliştirme Aşamaları ve İlerleme Durumu

### Yunus Recepoğlu (`23118080019`) — Auth, Depot, Carbon & Scheduler

* **Sorumlu Endpoint'ler:** `1-5`, `11-13`, `17-18`, `23`


* \[x\] **AŞAMA 1 — Çekirdek Altyapı, Auth & RBAC:** Flask kurulumu, SQLite/PostgreSQL uyumlu yapı, `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`, `GET /api/health` ve `@role_required` decorator'ı. ✅
* \[x\] **AŞAMA 2 — Kullanıcılar, Depo Limiti ve Karbon Verisi:** `GET/PUT /api/users`, `GET/PUT /api/depot`, `POST /api/carbon-intensity`. ✅
* \[x\] **AŞAMA 3 — Karbon Duyarlı Zamanlayıcı (Scheduler & Versioning):** `POST /api/schedules/generate`, `GET /api/schedules/{station_id}`, `GET /api/schedules/history` (`plan_version`, `expires_at`, `shortfall`). ✅
* \[x\] **AŞAMA 4 — Kesinti Simülasyonu ve Eski Plan Reddi:** Kalkış saati değişimi sonrası istasyonun eski sürümü reddedip güncel planı çekmesinin test edilmesi. ✅
* \[x\] **AŞAMA 5 — Entegrasyon ve Dokümantasyon:** PostgreSQL entegrasyonu, uçtan uca test ve OpenAPI/Swagger. ✅

---

#### Yunus'un Simülatör, Swagger ve Postman Çalıştırma Rehberi

Komutları proje kökünde, sanal ortam etkinken çalıştırın. Simülatör ve Postman sunucusu ortak `gridsync` tablolarına kayıt eklemez.

**1. Kesinti simülatörü** — Bellek içi SQLite kullanır, veritabanı bağlantısı gerekmez.

```bash
python3 -m simulator.outage_simulator
```

On adımda şunları gösterir: `ST-01` v1'i onaylar ve çevrimdışı olur, kalkış saati öne alınır, v2 üretilirken v1 kapasitesi ayrılır. İstasyon yeniden bağlanınca v2'yi alır, gecikmiş v1'i (`stale_version`) ve süresi dolmuş v3 kopyasını (`expired`) reddeder.

**2. Postman koleksiyonu** — Yalnızca bu bağlantıya özel geçici PostgreSQL tablolarında çalışır.

```bash
python3 -m postman.yunus
```

`Postman hazır` yazınca `postman/Yunus.postman_collection.json` ve `instance/yunus.postman_environment.json` dosyalarını içe aktarın, **GridSync EV - Yunus (local)** ortamını seçin ve **Run collection** ile tüm klasörleri sırayla, bir kez çalıştırın (57 istek, 77 kontrol). Yeni bir tur için sunucuyu `Ctrl+C` ile kapatıp yeniden başlatın ve yeni ortam dosyasını içe aktarın.

**3. Swagger UI** — Aynı sunucu açıkken <http://127.0.0.1:5056/api/docs> adresinde 23 endpoint geçici tablolarla denenebilir. `POST /api/auth/login` yanıtındaki `access_token` değerini **Authorize** alanına yapıştırın. Sayfa Swagger UI dosyalarını CDN'den yüklediği için internet gerekir. OpenAPI 3.0.3 belgesi `/api/openapi.json` adresindedir.

Asıl uygulamada (`PORT=5001 python3 app.py`) adres <http://localhost:5001/api/docs> olur. **Buradan gönderilen istekler ortak veritabanına yazılır.** `stations` tablosunun sahibi başka bir rolse, `station_plans` tablosu oluşturulmadan önce o rol bir kez `GRANT REFERENCES ON gridsync.stations TO gridsync_yunus;` çalıştırmalıdır.

### Kerem Kapısız (`22118080009`) — PostgreSQL, CRUD, Sessions & Reporting

Proje önerisinin 2. ve 5. sayfalarına göre sorumluluğum **6–10, 14–16 ve 19–22** numaralı 12 uç noktayı kapsıyor. 7. sayfadaki iş bölümüne göre kesinti sonrasında oturum kayıtlarının toparlanmasını ben göstereceğim. Plan güncelleme ve eski sürümün reddi Yunus’un senaryosunda.

**Sunum ve değerlendirme** — Bu 12 uç noktayı yalnızca Postman üzerinden göstereceğim. İstekleri, HTTP durum kodlarını, JSON yanıtlarını ve test sonuçlarını inceleyeceğiz. Kesinti sonrasında tekrarlanan olayların tüketimi artırmadığını oturum ayrıntılarından ve istatistiklerden doğrulayacağız.

| Aşama | Uç nokta numaraları | Kapsam |
|---|---|---|
| 1 | — | PostgreSQL şeması ve örnek kayıtlar |
| 2 | 6–8, 9–10, 19–20 | İstasyon ve araç işlemleri |
| 3 | 14, 21–22 | Sayaç olayları, oturum listesi ve ayrıntıları |
| 4 | 15–16 | Karbon karşılaştırması ve istatistikler |
| 5 | Mevcut uç noktalar | Oturum ve rapor testleri, dokümantasyon ve kesinti sonrası kurtarma gösterimi |

- [x] **Aşama 1 — PostgreSQL bağlantısı ve şema.** Flask, Supabase PostgreSQL’e bağlandı. `gridsync` şemasında `stations`, `vehicles`, `sessions` ve `session_events` oluşturuldu. Benzersiz `event_id` kısıtı aynı olayın ikinci kez kaydedilmesini engelliyor.
- [x] **Aşama 2 — İstasyon ve araç yönetimi.** Yedi API uç noktasıyla istasyon gücü ve durumu, araç ataması, enerji ihtiyacı ve kalkış saati yönetiliyor. Araç silindiğinde eski oturumlar korunuyor.
- [x] **Aşama 3 — Şarj olaylarının eşleştirilmesi.** İstasyon olay gönderebiliyor, kendi oturumlarını listeleyip ayrıntılarını görebiliyor. `STOP` önce gelirse kayıt bekliyor. Aynı olay tekrar geldiğinde yalnızca tekrar sayısı artıyor.
- [x] **Aşama 4 — Raporlama ve istatistikler.** `GET /api/statistics` ölçülen tüketimi, oturum durumlarını ve tekrarları topluyor. `GET /api/reports/carbon` aynı plan sürümünde hemen şarj ile akıllı şarjın tahmini emisyonlarını karşılaştırıyor.
- [x] **Aşama 5 — Entegrasyon ve kurtarma testleri.** İstasyonun çevrimdışı kuyruğu, kaybolan HTTP yanıtı, yeniden gönderim ve eşzamanlı istekler sınandı. Plan sürümü oturum ve karbon raporunda doğrulandı. Postman koleksiyonu ve API örnekleri güncellendi.
- [x] **Aşama 5 sonrası ek çalışma — #24–26.** Yönetici düzeltmesi, istasyonun planı uygulama bildirimi ve asenkron planlama durumu [ayrı bir Postman koleksiyonunda](postman/Operations.postman_collection.json) birlikte sınandı. Önerideki 23 uç noktayla birlikte ana uygulamada 26 işlevsel uç nokta var.

#### Kerem’in son durumu · 29 Aralık 2026

**Aşama 5 tamamlandı.** Geçici PostgreSQL üzerinde planlayıcının ürettiği sürümü istasyon teslim aldı. Aynı sürümle kapanan oturumda 18 kWh ölçüldü. Karbon raporunda 18 kWh için 300 g CO₂e/kWh yoğunlukla 5,4 kg CO₂e hesaplandı. Ortak veritabanına örnek veri eklenmedi.

**Ortak Supabase kurulumu** — `gridsync_yunus` rolüne dış anahtar tanımlayabilmesi için yalnızca `gridsync.stations.id` sütununda `REFERENCES` yetkisi verildi. Tablo genelinde ek yetki gerekmiyor. `depot_config`, `carbon_intensities`, `charging_plans` ve `station_plans` tablolarını Yunus kendi rolüyle oluşturacak. Kerem’in ek tabloları `session_resolutions`, `applied_plans` ve `schedule_jobs`. Ortak kurulumdan bağımsız olarak üç yeni uç nokta yerel PostgreSQL ile denenebilir.

- [Modellerde](models.py) `Station.id` ve `Vehicle.station_id` metin tipinde. İstasyon gücü `rated_power_kw`, araç ihtiyacı `required_energy_kwh` alanında tutuluyor. `available_from` ve `departure_time` UTC kullanıyor. Arşivli araçlar `archived_at` ile ayırt ediliyor.
- [Oturum servisi](services/session_service.py) sürüm gönderildiğinde yayımlanmış plandaki istasyon ve araç eşleşmesini kontrol eder. [Rapor servisi](services/report_service.py) her sürümün hesaplama girdilerini `carbon_report_inputs` tablosundan okur.

#### Kerem’in Postman testleri · Aşama 2–5

[Postman koleksiyonu](postman/Kerem.postman_collection.json) 12 uç noktayı tur başına 28 istek ve 51 kontrolle sınar. [Yerel test sunucusu](postman/kerem.py) aynı Flask modüllerini kullanır. Test için oluşturulan JWT’ler ve iki örnek plan sayesinde giriş, plan üretme veya karbon verisi yükleme isteği gönderilmez. Testler PostgreSQL’de tek bağlantıya özel geçici tablolarda çalışır. Ortak `gridsync` tablolarına kayıt eklenmez.

1. Proje kökünde PostgreSQL bağlantısı ayarlıyken PowerShell’de `.\.venv\Scripts\python.exe -m postman.kerem` çalıştırın. Terminalde `Postman hazır` yazınca sunucuyu açık bırakın.
2. Postman masaüstünde **Import** ile `postman/Kerem.postman_collection.json` ve sunucunun oluşturduğu `instance/kerem.postman_environment.json` dosyalarını içe aktarın. **GridSync EV - Kerem (local)** ortamını seçin. Ortam dosyasını paylaşmayın.
3. **Run collection** ile tüm klasörleri sırasıyla çalıştırın. Bir çalıştırma için **Iterations = 1** kullanın. Aynı sunucuda paralel çalıştırmalar ortak test istasyonunun toplamlarını etkiler.
4. Sonuçları kaydettikten sonra sunucuyu `Ctrl+C` ile durdurun. Bağlantı kapanır, geçici ortam dosyası silinir. JWT’ler 60 dakika geçerlidir. Sunucuyu yeniden başlattığınızda yeni ortam dosyasını içe aktarın.

| Senaryo | Başarı ölçütü |
|---|---|
| İstasyon ve araç | İstasyon 22 kW, güncellenen araç talebi 18 kWh olmalı. Yetkisiz güç değişikliği 403 dönmeli. |
| Sırasız ve tekrar eden olaylar | `STOP → STOP → START → START` sonunda bir kapalı oturum, iki özgün olay ve iki tekrar olmalı. Aynı kimlikle farklı sayaç değeri 409 dönmeli. |
| Arşiv ve tüketim | Arşivlenen araç aktif listeden çıkmalı. Geçmiş oturum korunmalı. İstasyon toplamı tam `118,125 − 100,125 = 18 kWh` artmalı. |
| Örnek karbon raporu | Eşit 10 kWh için fark 4 kg CO₂e olmalı. 2,5 kWh açık olan planda tasarruf `null` olmalı. |
| Kayıp HTTP yanıtı | `ST-01` için 1 kapalı oturum, 2 özgün olay, 1 tekrar ve 10 kWh görülmeli. |
| Geçersiz plan | Olmayan bir sürümle veya süresi dolduktan sonra başlatılan oturum `409` dönmeli. İstatistikler değişmemeli. |

**29 Aralık 2026 tarihli sonuç** — Newman ile art arda iki turda 56 istek ve 102 kontrol başarılı oldu. Kayıp yanıt senaryosu sunucu her açıldığında bir kez çalışır. Koleksiyonun her turu bu oturumun sonucunu yeniden denetler.

Geliştirme sırasında aynı koleksiyonu komut satırından da sınamak isterseniz test sunucusu açıkken ikinci bir terminalde aşağıdaki komutu çalıştırın. Bu isteğe bağlı adım Node.js gerektirir. Sonuç dosyası Git dışında kalır.

```powershell
npx --yes newman@6.2.3 run postman/Kerem.postman_collection.json -e instance/kerem.postman_environment.json -n 2 -r cli,junit --reporter-junit-export instance/kerem-results.xml
```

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

PostgreSQL'de ORM sorguları `gridsync` şemasını kullanır. Ham SQL yazarken tablo adını `gridsync.stations` gibi şemayla belirtin. [Kurulum kodu](operations.py), iki proje rolüyle çalışırken her role yalnızca kendi eksik tablolarını kurar. Mevcut tabloların sahipliği değişmez. Sıfırdan kurulumda önce Kerem’in rolüyle `stations` oluşturulur ve Yunus’a `stations.id` için `REFERENCES` izni verilir. Ardından Yunus’un rolüyle `users` ve planlama tabloları kurulur. Yönetici hesabı yoksa bu aşamada oluşturulur. Ortak veritabanını kullanıma açmadan önce varsayılan yönetici parolasını değiştirin.

### Aşama 1 kontrolleri

Sanal ortam etkinken `python -m unittest discover -s tests -v` komutuyla yerel testleri çalıştırın. Birim testleri geçici dosyalar ve bellekte SQLite kullanır. Aşama 5 entegrasyon testleri ayrı bir yerel PostgreSQL sunucusu başlatır. Uygulamanın çalışma ortamı PostgreSQL'dir.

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

Aracın kimliğinin `1` olduğunu varsayalım. Bu örnekte plan sürümü belirtilmiyor. Aşağıdaki istekleri aynı istasyonun JWT'siyle `POST /api/sessions/events` adresine gönderin.

1. Şarj bitişi önce ulaşır. Sunucu `201` döner ve oturum `PENDING` olur. Aynı isteği tekrar gönderince `200`, `duplicate: true` ve `retry_count: 1` döner.

   ```json
   {
     "session_id": "5534f188-0a6d-400a-b2c6-e3e27b8e1393",
     "event_id": "25e3fc10-c1e5-4bda-94b6-bc0ab579357f",
     "event_type": "STOP",
     "vehicle_id": 1,
     "occurred_at": "2026-12-25T20:00:00+03:00",
     "meter_kwh": 118.125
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
     "meter_kwh": 100.125
   }
   ```

`START` önce gelirse oturum `ACTIVE` olur. Her iki ölçüm gelene kadar `energy_kwh` değeri `null` kalır. `plan_version` isteğe bağlıdır ve iki olayda da aynı olmalıdır. Saat dilimi zorunludur. Ölçüm zamanı `occurred_at`, sunucunun teslim alma zamanı `received_at` alanında tutulur.

Sürüm gönderilirse o planda istasyon ve araca enerji ayrılmış olmalıdır. İki ölçüm de planın yayımlanma anından önce olamaz. `START` planın süresi dolmadan gerçekleşmelidir. Geçerli bir başlangıcın `STOP` ölçümü daha sonra gerçekleşebilir. Kesinti sırasında yeni bir sürüm yayımlanırsa sunucu gecikmiş ölçümleri olayda belirtilen sürümle karşılaştırır.

PostgreSQL aynı araç için gelen işlemleri araç satırını kilitleyerek sıralar. Oturum ve olay tek işlemde kaydedilir. Aynı kimlikle farklı içerik, aynı oturumda aynı tür için ikinci kimlik, azalan sayaç veya başlangıçtan önceki bitiş zamanı `409` döndürür. Böyle bir istekte oturum, olay ve tekrar sayısı değişmez.

## Aşama 4 — Raporlama ve istatistikler

İki uç nokta da `admin` ve `fleet_manager` rollerine açıktır. JWT yoksa `401`, istasyon rolüyle erişimde `403`, geçersiz sorgu parametresinde `400` döner.

### 16 · GET /api/statistics

Varsayılan kapsam tüm filodur. Tek istasyon için `GET /api/statistics?station_id=ST-01` kullanılır. Örnek yanıt aşağıdadır.

```json
{"total_kwh": 18.0, "active_sessions": 0, "pending_sessions": 0, "closed_sessions": 1, "retries": 2}
```

`total_kwh` yalnızca kapanmış oturumların sayaç farklarını içerir. Tekrarlar olaylardan ayrı toplanır. Tek SQL sorgusu sayesinde sayaçlar aynı veritabanı görünümünden okunur. Araç arşivlense veya istasyonu değişse bile geçmiş tüketim oturumun ait olduğu istasyonda kalır. Kayıt yoksa değerler sıfırdır.

### 15 · GET /api/reports/carbon

En yüksek yayımlanmış sürümü okumak için parametresiz çağırın. Geçmiş bir plan için `GET /api/reports/carbon?plan_version=2` kullanın. İlgili sürüm veya henüz hiçbir plan yoksa `404` döner. Kayıtlı plan limitleri ya da zaman aralıkları tutarsızsa `409` döner.

**Planlayıcıyla bağlantı** — Rapor tek depo için her `plan_version` değerini ayrı tutar. [Planlayıcı](services/scheduler_service.py), planı yayımladığı veritabanı işlemi içinde, commit öncesinde [örnek girdideki](examples/carbon_plan.json) biçimle aşağıdaki çağrıyı yapar.

```python
from services.report_service import record_report_input

record_report_input(plan_version, snapshot)
```

Fonksiyon kendi başına commit yapmaz. Plan geri alınırsa rapor girdisi de geri alınır. Aynı sürüm ve içerik tekrar gelirse ikinci satır oluşmaz. Aynı sürümün farklı içerikle yazılması `ValueError` üretir. Böylece bugünkü araç veya istasyon ayarlarının değişmesi geçmiş hesapları etkilemez.

- `requests` o sürümdeki araçların istasyon, zaman aralığı ve kWh taleplerini içerir. `depot_limit_kw` ve `station_limits_kw` iki plan için ortaktır.
- `periods` saat dilimi belirtilmiş, sıralı ve bitişik aralıklardır. Varış ve kalkış anlarında aralıkları bölün. `smart_kwh` içindeki anahtar, araç kimliğinin metin biçimidir. Değer o aralıkta planlanan kWh miktarıdır.
- Hemen şarjda önce gelen araç önce enerji alır. Eşitlikte önce kalkış zamanı, sonra araç kimliği kullanılır. İki plan da her aralıkta istasyon ve deponun kW sınırına uyar.
- Tahmini emisyon her aralık için `kWh × carbon_g_per_kwh` ile gram olarak hesaplanır. Toplam 1000'e bölünerek kg CO₂e cinsine dönüştürülür. Örnek girdide 10 kWh için hemen şarj 5 kg, akıllı şarj 1 kg, fark 4 kg CO₂e'dir. Akıllı plan daha fazla emisyona yol açarsa fark negatiftir.
- Herhangi bir aracın talebi karşılanmadığında `unmet_vehicle_kwh` açığı araç bazında verir. Açık varsa veya kullanılan bir aralığın karbon yoğunluğu eksikse `comparable=false`, `savings_kg_co2e=null` olur. `issues` nedeni belirtir.

### Testler

Sanal ortamda `python -m unittest discover -s tests -v` komutu yerel testleri çalıştırır. Yalnızca Aşama 4 için `python -m unittest discover -s tests -p "test_*report*.py" -v` ve `python -m unittest discover -s tests -p "test_statistics.py" -v` komutlarını kullanabilirsiniz. Örnek JSON ortak veritabanına otomatik yüklenmez.

## Aşama 5 — Kesintiden sonra oturum kurtarma

1. [İstasyon simülatörü](simulator/session_recovery.py) çevrimdışıyken 100 ve 110 kWh ölçümlerini [yerel kuyruğa](simulator/session_outbox.py) yazar. İstasyon başına tek gönderici vardır. Kuyruk yerel SQLite dosyasında tutulur. JWT dosyaya yazılmaz.
2. Gönderici `START` isteğini Flask’a iletir ve ilk HTTP yanıtını okumadan bağlantıyı kapatır. Kuyruğu yeniden açtığında iki ölçüm de hâlâ bekler. Aynı kimliklerle tekrar gönderir. Yalnızca oturum ve olay kimlikleri eşleşen başarılı bir yanıt aldığında ilgili ölçümü kuyruktan siler.
3. Postman’da **Aşama 5** klasörünü açın. **#22** ile başlangıç olayında `retry_count=1`, bitişte `retry_count=0` olduğunu görün. **#14** ile iki geçersiz başlangıcın reddedildiğini, **#16** ile istasyon tüketiminin `110 − 100 = 10 kWh` kaldığını doğrulayın.

### Eşzamanlılık ve plan entegrasyonu

[PostgreSQL testleri](tests/test_session_postgresql.py) tek oturum için 20 ayrı bağlantıdan 10 başlangıç ve 10 bitiş isteği gönderir. İki olay ilk kez kaydedilir (`201`), 18 tekrar onaylanır (`200`). Bir kapalı oturum ve 18 kWh tüketim oluşur. Aynı olay kimliğiyle iki farklı sayaç değeri yarışırsa biri kaydedilir, diğeri `409` alır. Ayrı bir test plan üretiminden başlayıp oturum ve karbon raporunun sürümünü karşılaştırır.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_session_postgresql.py" -v
```

Testler geçici bir veri dizininde yalnızca yerel bağlantı kabul eden bir PostgreSQL sunucusu başlatır ve sonunda kapatır. Ortak `.env` bağlantısı kullanılmaz. `postgres`, `initdb` ve `pg_ctl` bulunamazsa bu testler atlanır. Gerekirse `PG_BIN` ortam değişkenini PostgreSQL kurulumunun `bin` dizinine ayarlayın.

## Proje önerisine ek üç uç nokta

| No | İstek | Kim kullanır? | Sonuç |
|---|---|---|---|
| 24 | `POST /api/sessions/{id}/resolutions` | Yönetici | Eksik veya yanlış sayaç ölçümünü gerekçesiyle düzeltir. |
| 25 | `PUT /api/stations/{id}/applied-plan` | Yalnızca ilgili istasyon | Teslim alınan güncel planın uygulandığı zamanı kaydeder. |
| 26 | `GET /api/schedule-jobs/{id}` | Yönetici veya işi başlatan filo yöneticisi | Planlama işinin durumunu ve başarılıysa üretilen sürümü döndürür. |

### Postman ile uçtan uca gösterim

1. PostgreSQL araçları ve proje bağımlılıkları kurulu olmalı. Proje kökünde `.\.venv\Scripts\python.exe -m postman.operations` çalıştırın. Yerel sunucu `127.0.0.1:5057` adresinde açılır. Ayrı işçi de otomatik başlar.
2. Postman’a [Operations koleksiyonunu](postman/Operations.postman_collection.json) ve açılışta oluşturulan `instance/operations.postman_environment.json` dosyasını aktarın. **GridSync EV - Operations (local)** ortamını seçin. JWT içeren ortam dosyasını paylaşmayın.
3. **Run collection** ile klasörleri sırayla tek tur çalıştırın. Koleksiyon istasyonu, araç talebini, depo limitini ve karbon dönemini API üzerinden kaydeder. Planlayıcı bu kayıtlardan bir sürüm üretir. İstasyon sürümü alıp uygular. Yönetici eksik bitiş ölçümünü tamamlar.
4. **#16** ile tek kapalı oturumu ve 10 kWh tüketimi, **#15** ile aynı plan için tahmini 3 kg CO₂e değerini kontrol edin. İş henüz bitmediyse **#26** yeniden sorgulanır. Bu yüzden istek ve kontrol sayısı değişebilir.
5. Sunucuyu `Ctrl+C` ile kapatın. Yerel küme, test kayıtları ve ortam dosyası temizlenir. Yeni bir tur için sunucuyu yeniden başlatıp yeni ortamı içe aktarın.

Bu gösterimde yalnızca kullanıcılar ve kısa ömürlü JWT’ler önceden hazırlanır. İstasyon, araç, plan, rapor ve ölçümler aynı PostgreSQL kümesinde gerçek servislerden geçer. İstemci ve işçi ayrı bağlantılar kullanır. Ortak Supabase bağlantısı gerekmez.

### #24 · Yönetici düzeltmesi

Oturum UUID’sini yola yazın. Örneğin başlangıç sayacı 100 kWh olan bir oturumun eksik bitiş ölçümünü şu gövdeyle bildirebilirsiniz.

```json
{
  "resolution_id": "04bbf57b-42b4-48fe-a05c-05b03413c8d4",
  "event_type": "STOP",
  "occurred_at": "2026-12-25T17:00:00Z",
  "meter_kwh": 110,
  "reason": "İstasyon kayıt defterinden doğrulanan bitiş ölçümü"
}
```

İlk kayıt `201`, aynı yönetici ve aynı içerikle tekrar `200` döner. Aynı kimliği farklı verilerle kullanmak, bitişi başlangıçtan önceye almak veya sayacı geriye götürmek `409` döndürür. Ham istasyon olayları saklanır. Düzeltme kaydı yöneticiyi, gerekçeyi, zamanı ve önceki/yeni değerleri içerir. İstatistikler düzeltilmiş oturumdan hesaplanır. Geç gelen bir ölçüm yönetici kararının üzerine yazamaz.

### #25 · Planın uygulanması

İstasyon kendi JWT’siyle önce **#13** üzerinden planı alır. Bu işlem `acknowledged_at` alanını doldurur. Planı uyguladıktan sonra **#25** ile örneğin `{"plan_version": 3}` gönderir. İlk bildirimde kaydedilen `applied_at` yinelenen istekte korunur. Alınmamış, eskimiş veya süresi geçmiş sürüm `409` döndürür. Planlayıcının mevcut kapasite rezervasyon kuralları korunur.

### #26 · Asenkron planlama

Ana uygulamada API sunucusuna ek olarak aynı veritabanına bağlı ikinci bir terminalde işçiyi başlatın. Yukarıdaki yerel Postman gösteriminde bu adımı atlayın.

```powershell
.\.venv\Scripts\python.exe -m flask --app app schedule-worker
```

**#12** için `POST /api/schedules/generate` çağrısı varsayılan olarak senkron çalışıp `201` döner. Arka planda çalıştırmak için `Prefer: respond-async` başlığını ekleyin. Yanıt kaybolduğunda aynı isteği güvenle yinelemek için `Idempotency-Key` başlığına bir UUID yazın. İsteğe bağlı gövde örneği `{"validity_minutes": 240}`.

- `202` yanıtındaki `Location` adresine **#26** ile GET isteği gönderin. `QUEUED` işçi beklediğini, `RUNNING` işlendiğini gösterir. Bu aşamada `Retry-After` başlığı tekrar sorgulama aralığını verir.
- `SUCCEEDED` durumunda `plan_version` ile **#13** ve **#15** kontrol edilir. `FAILED` durumunda `error` alanı incelenir. Yeni bir iş başlatmak için yeni anahtar kullanılır.
- İşçiler PostgreSQL’de `FOR UPDATE SKIP LOCKED` ile farklı işleri alır. Plan, rapor girdisi ve işin başarı durumu tek işlemde kaydedilir. İşçi kesintisinden sonra kilidi kalmamış ve beş dakikadır `RUNNING` durumundaki iş tekrar alınabilir.
