# FiyatFişi — Ürün Fiyat Analiz Otomasyonu (Tam Proje)

Bu klasör, şimdiye kadar konuştuğumuz her şeyin **tek, çalışan Flask uygulamasında**
birleştirilmiş halidir:

1. **Tanıtım sayfası** (`/`) — modern, "fiyat fişi" temalı landing page
2. **Kullanıcı paneli** (`/uygulama`) — giriş/kayıt, paket satın alma (iyzico), ürün arama
3. **Backend API** — kimlik doğrulama (JWT), ödeme (iyzico), kredi sistemi
4. **Otomasyon motoru** — fotoğraftan ürün tanıma (Claude Vision) + fiyat/toptancı
   taraması (SerpApi) + PDF rapor üretimi

## Klasör Yapısı

```
final_proje/
├── app.py                     # Flask uygulaması — tüm rotalar burada
├── models.py                  # Veritabanı modelleri (Kullanıcı, Ödeme, Arama Geçmişi)
├── payment.py                 # iyzico ödeme entegrasyonu
├── urun_otomasyon.py          # Ürün tanıma + fiyat/toptancı tarama + PDF üretimi
├── requirements.txt           # Python bağımlılıkları
├── .env.example                # Örnek ortam değişkenleri dosyası
└── templates/
    ├── index.html             # Tanıtım / pazarlama sayfası (ana sayfa "/")
    ├── uygulama.html           # Giriş + paket satın alma + ürün arama paneli ("/uygulama")
    ├── odeme_basarili.html     # iyzico ödeme sonrası başarı sayfası
    └── odeme_basarisiz.html    # iyzico ödeme sonrası hata sayfası
```

## Render.com'da Yayınlama (Kod Yazmadan, Kendi Bilgisayarınızda Hiçbir Şey Çalıştırmadan)

Bu projeyi kendi bilgisayarınızda Python kurmadan, gerçek bir internet adresinden
(`https://...onrender.com`) yayınlamak için:

1. **GitHub** hesabı açın (github.com) → bu klasördeki **tüm dosyaları** (klasörün
   kendisini değil, içindekileri) yeni bir repoya sürükle-bırak ile yükleyin.
2. **Render.com**'a GitHub hesabınızla giriş yapın.
3. **New +** → **Web Service** → yüklediğiniz repoyu seçin.
4. Ayarlar:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app`
   - **Plan:** Free
5. **Environment Variables** bölümüne `.env.example` dosyasındaki tüm anahtarları
   gerçek değerleriyle tek tek ekleyin (`ANTHROPIC_API_KEY`, `SERPAPI_KEY`,
   `IYZICO_API_KEY`, `IYZICO_SECRET_KEY`, `JWT_SECRET_KEY`, `PUBLIC_BASE_URL`).
6. **Create Web Service** → birkaç dakika içinde size çalışan bir link verilir.

**Önemli — Veritabanı Kalıcılığı:** Render'ın ücretsiz planında dosya sistemi
kalıcı değildir; her yeniden başlatmada/deploy'da SQLite veritabanı (`otomasyon.db`)
sıfırlanır, yani kayıtlı kullanıcılar ve krediler silinir. Ciddi/canlı kullanım için:
- Render'ın ücretsiz **PostgreSQL** eklentisini ekleyin
- `app.py` içindeki `SQLALCHEMY_DATABASE_URI` satırını Render'ın size vereceği
  PostgreSQL bağlantı adresiyle değiştirin

Test/demo amaçlı kullanım için SQLite ile başlamak yeterlidir.

## Kurulum (Kendi Bilgisayarınızda Çalıştırmak İsterseniz)

```bash
cd final_proje
pip install -r requirements.txt
cp .env.example .env
# .env dosyasını gerçek API anahtarlarınızla doldurun
export $(cat .env | xargs)        # Linux/Mac
python app.py
```

Tarayıcıda `http://localhost:5000` adresine gidin:
- **Ana sayfa** → tanıtım sitesi, "Ücretsiz Dene" / "Paketi Seç" butonları `/uygulama`'ya yönlenir
- **`/uygulama`** → kullanıcı kayıt olur, paket satın alır, fotoğraf yükleyip analiz yaptırır

## Akışın Tamamı (uçtan uca)

```
Ziyaretçi "/" sayfasına gelir
        │
        ▼
"Paketi Seç" butonuna tıklar  ──▶  /uygulama?paket=paket_50 sayfasına yönlenir
        │
        ▼
Kayıt olur / giriş yapar (JWT token alır)
        │
        ▼
Seçili paket otomatik işaretlenir → "Satın Al ve Öde"
        │
        ▼
/api/odeme/baslat çağrılır → iyzico Checkout Form linki alınır
        │
        ▼
Kullanıcı iyzico'nun güvenli sayfasında kart bilgisini girer
        │
        ▼
iyzico, ödemeyi sunucunuza /api/odeme/geri-bildirim ile bildirir
        │
        ▼
Sunucu token'ı iyzico'ya sorup doğrular → kredi hesaba eklenir
→ odeme_basarili.html gösterilir
        │
        ▼
Kullanıcı /uygulama paneline döner, ürün fotoğrafı yükler
        │
        ▼
/api/urun-ara çağrılır:
  1) Claude Vision ile ürün tanınır
  2) SerpApi ile Google Shopping + pazaryeri fiyatları taranır
  3) SerpApi ile toptancı/üretici kaynakları aranır
  4) PDF rapor üretilir, 1 kredi düşülür
        │
        ▼
Kullanıcı PDF raporu indirir
```

## Gerekli API Anahtarları

| Anahtar | Ne için | Nereden |
|---|---|---|
| `ANTHROPIC_API_KEY` | Ürün tanıma (vision) | console.anthropic.com |
| `SERPAPI_KEY` | Google Shopping + toptancı arama | serpapi.com |
| `IYZICO_API_KEY` / `IYZICO_SECRET_KEY` | Ödeme tahsilatı | merchant.iyzipay.com (önce sandbox) |
| `JWT_SECRET_KEY` | Oturum imzalama | kendiniz üretin (`python -c "import secrets; print(secrets.token_hex(32))"`) |

## Paketler

| Paket | Arama Hakkı | Fiyat |
|---|---|---|
| Başlangıç (`paket_20`) | 20 | 1.000 TL |
| Standart (`paket_50`) | 50 | 3.000 TL |
| Pro (`paket_100`) | 100 | 5.000 TL |

## Canlıya Almadan Önce Kontrol Listesi

- [ ] iyzico'da gerçek merchant hesabı açıldı, IBAN tanımlandı
- [ ] `.env` içindeki tüm anahtarlar gerçek (sandbox değil) değerlerle dolduruldu
- [ ] `JWT_SECRET_KEY` güçlü ve gizli
- [ ] SQLite yerine PostgreSQL/MySQL kullanılıyor (üretim için)
- [ ] HTTPS ile yayınlanıyor (sertifika kurulu)
- [ ] `rapor_indir` endpoint'inde dosya sahiplik kontrolü eklendi
- [ ] Bir sunucuya/hosting'e deploy edildi (Railway, Render, bir VPS vb.)

Detaylı endpoint dokümantasyonu ve curl örnekleri için kod içindeki yorumlara
ve önceki mesajlardaki API dokümantasyonuna bakabilirsiniz.
