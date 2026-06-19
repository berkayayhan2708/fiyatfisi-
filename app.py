# -*- coding: utf-8 -*-
"""
ÜRÜN FİYAT ANALİZ OTOMASYONU - ABONELİK / KREDİ SİSTEMLİ BACKEND API
=====================================================================

Paketler:
  20 arama  -> 1.000 TL
  50 arama  -> 3.000 TL
  100 arama -> 5.000 TL

Akış:
  1) Kullanıcı kayıt olur / giriş yapar (JWT token alır)
  2) Paket satın alır -> iyzico Checkout Form ile ödeme yapar
  3) Ödeme onaylanınca kredi_bakiye hesabına yazılır
  4) Her ürün araması 1 kredi düşer; kredi 0 ise arama engellenir

KURULUM
-------
pip install -r requirements.txt

GEREKLİ ORTAM DEĞİŞKENLERİ
---------------------------
ANTHROPIC_API_KEY     -> ürün tanıma (vision)
SERPAPI_KEY           -> Google Shopping + toptancı arama
JWT_SECRET_KEY         -> rastgele uzun bir string (oturum imzalama)
IYZICO_API_KEY         -> iyzico merchant panel
IYZICO_SECRET_KEY      -> iyzico merchant panel
IYZICO_BASE_URL         -> sandbox: https://sandboxapi.iyzipay.com | canlı: https://api.iyzipay.com

ÇALIŞTIRMA
----------
python app.py
# -> http://localhost:5000
"""

import os
import uuid
import json
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, request, jsonify, send_from_directory, render_template, redirect
from flask_sqlalchemy import SQLAlchemy
import jwt

from models import db, Kullanici, Odeme, AramaGecmisi, PAKETLER
from payment import odeme_formu_baslat, odeme_sonucu_dogrula
import urun_otomasyon  # bir önceki adımda hazırlanan tanıma/arama/PDF fonksiyonları

# ---------------------------------------------------------------------------
# UYGULAMA KURULUMU
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///otomasyon.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_DIR"] = "uploads"
app.config["REPORT_DIR"] = "reports"

JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "guvensiz-varsayilan-anahtar-DEGISTIRIN")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:5000")

db.init_app(app)

with app.app_context():
    db.create_all()


@app.get("/")
def ana_sayfa():
    """Tanıtım / pazarlama sayfası (FiyatFişi landing page)."""
    return render_template("index.html")


@app.get("/uygulama")
def uygulama_sayfasi():
    """Kullanıcı giriş/kayıt + paket satın alma + ürün arama paneli."""
    return render_template("uygulama.html")


# ---------------------------------------------------------------------------
# JWT YARDIMCI FONKSİYONLARI
# ---------------------------------------------------------------------------
def token_uret(kullanici_id: int) -> str:
    payload = {
        "kullanici_id": kullanici_id,
        "exp": datetime.utcnow() + timedelta(days=7),
        "iat": datetime.utcnow(),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm="HS256")


def giris_gerekli(f):
    """Endpoint'i korumak için decorator. Authorization: Bearer <token> bekler."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"hata": "Yetkilendirme başlığı eksik. 'Authorization: Bearer <token>' gönderin."}), 401
        token = auth_header.split(" ", 1)[1]
        try:
            payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return jsonify({"hata": "Oturum süresi dolmuş, tekrar giriş yapın."}), 401
        except jwt.InvalidTokenError:
            return jsonify({"hata": "Geçersiz token."}), 401

        kullanici = Kullanici.query.get(payload["kullanici_id"])
        if not kullanici:
            return jsonify({"hata": "Kullanıcı bulunamadı."}), 401

        request.kullanici = kullanici
        return f(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# 1) KULLANICI KAYIT / GİRİŞ
# ---------------------------------------------------------------------------
@app.post("/api/kayit")
def kayit():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    sifre = data.get("sifre") or ""
    ad_soyad = data.get("ad_soyad", "")

    if not email or "@" not in email:
        return jsonify({"hata": "Geçerli bir e-posta giriniz."}), 400
    if len(sifre) < 6:
        return jsonify({"hata": "Şifre en az 6 karakter olmalı."}), 400
    if Kullanici.query.filter_by(email=email).first():
        return jsonify({"hata": "Bu e-posta zaten kayıtlı."}), 409

    kullanici = Kullanici(email=email, ad_soyad=ad_soyad, kredi_bakiye=0)
    kullanici.sifre_belirle(sifre)
    db.session.add(kullanici)
    db.session.commit()

    token = token_uret(kullanici.id)
    return jsonify({"mesaj": "Kayıt başarılı.", "token": token, "kullanici": kullanici.to_dict()}), 201


@app.post("/api/giris")
def giris():
    data = request.get_json(force=True) or {}
    email = (data.get("email") or "").strip().lower()
    sifre = data.get("sifre") or ""

    kullanici = Kullanici.query.filter_by(email=email).first()
    if not kullanici or not kullanici.sifre_dogrula(sifre):
        return jsonify({"hata": "E-posta veya şifre hatalı."}), 401

    token = token_uret(kullanici.id)
    return jsonify({"mesaj": "Giriş başarılı.", "token": token, "kullanici": kullanici.to_dict()})


@app.get("/api/profil")
@giris_gerekli
def profil():
    return jsonify({"kullanici": request.kullanici.to_dict()})


# ---------------------------------------------------------------------------
# 2) PAKETLER VE ÖDEME (iyzico)
# ---------------------------------------------------------------------------
@app.get("/api/paketler")
def paketler():
    return jsonify({"paketler": PAKETLER})


@app.post("/api/odeme/baslat")
@giris_gerekli
def odeme_baslat():
    """Seçilen paket için iyzico Checkout Form başlatır.
    Dönen 'paymentPageUrl' veya 'checkoutFormContent' frontend'de gösterilir."""
    data = request.get_json(force=True) or {}
    paket_kodu = data.get("paket_kodu")

    if paket_kodu not in PAKETLER:
        return jsonify({"hata": f"Geçersiz paket kodu. Geçerli kodlar: {list(PAKETLER.keys())}"}), 400

    paket = PAKETLER[paket_kodu]
    conversation_id = str(uuid.uuid4())

    odeme = Odeme(
        kullanici_id=request.kullanici.id,
        paket_kodu=paket_kodu,
        tutar_tl=paket["fiyat_tl"],
        arama_hakki=paket["arama_hakki"],
        iyzico_conversation_id=conversation_id,
        durum="beklemede",
    )
    db.session.add(odeme)
    db.session.commit()

    callback_url = f"{PUBLIC_BASE_URL}/api/odeme/geri-bildirim"
    try:
        sonuc_json = odeme_formu_baslat(conversation_id, request.kullanici, paket_kodu, paket, callback_url)
    except Exception as e:
        return jsonify({"hata": f"iyzico isteği başarısız: {e}"}), 502

    sonuc = json.loads(sonuc_json)
    if sonuc.get("status") != "success":
        odeme.durum = "basarisiz"
        db.session.commit()
        return jsonify({"hata": "Ödeme formu başlatılamadı.", "detay": sonuc}), 502

    return jsonify({
        "mesaj": "Ödeme formu oluşturuldu. Kullanıcıyı paymentPageUrl'e yönlendirin "
                 "veya checkoutFormContent'i sayfanıza gömün.",
        "odeme_id": odeme.id,
        "paymentPageUrl": sonuc.get("paymentPageUrl"),
        "checkoutFormContent": sonuc.get("checkoutFormContent"),
        "token": sonuc.get("token"),
    })


@app.post("/api/odeme/geri-bildirim")
def odeme_geri_bildirim():
    """iyzico, ödeme tamamlandığında KULLANICININ TARAYICISINI bu URL'e
    POST ile yönlendirir (form auto-submit). Bu yüzden JSON değil, kullanıcının
    göreceği bir HTML sonuç sayfası döndürüyoruz.

    Güvenlik: gelen form verisine asla güvenilmez; sadece 'token' alınır ve
    iyzico'nun sunucusuna geri sorulup (odeme_sonucu_dogrula) gerçek sonuç
    bu şekilde öğrenilir."""
    token = request.form.get("token") or (request.get_json(silent=True) or {}).get("token")
    if not token:
        return render_template("odeme_basarisiz.html", hata_mesaji="Ödeme token'ı alınamadı."), 400

    try:
        sonuc_json = odeme_sonucu_dogrula(token)
    except Exception as e:
        return render_template("odeme_basarisiz.html", hata_mesaji=f"Doğrulama hatası: {e}"), 502

    sonuc = json.loads(sonuc_json)
    conversation_id = sonuc.get("conversationId")
    odeme = Odeme.query.filter_by(iyzico_conversation_id=conversation_id).first()
    if not odeme:
        return render_template("odeme_basarisiz.html", hata_mesaji="Eşleşen ödeme kaydı bulunamadı."), 404

    # Aynı ödemenin iki kez işlenmesini (örn. kullanıcı sayfayı yenilerse) engelle
    if odeme.durum == "basarili":
        kullanici = Kullanici.query.get(odeme.kullanici_id)
        return render_template("odeme_basarili.html", arama_hakki=odeme.arama_hakki,
                                yeni_bakiye=kullanici.kredi_bakiye)

    if sonuc.get("paymentStatus") == "SUCCESS":
        odeme.durum = "basarili"
        odeme.iyzico_payment_id = sonuc.get("paymentId")
        kullanici = Kullanici.query.get(odeme.kullanici_id)
        kullanici.kredi_bakiye += odeme.arama_hakki
        db.session.commit()
        return render_template("odeme_basarili.html", arama_hakki=odeme.arama_hakki,
                                yeni_bakiye=kullanici.kredi_bakiye)
    else:
        odeme.durum = "basarisiz"
        db.session.commit()
        return render_template("odeme_basarisiz.html", hata_mesaji=sonuc.get("errorMessage"))


@app.get("/api/odemelerim")
@giris_gerekli
def odemelerim():
    odemeler = Odeme.query.filter_by(kullanici_id=request.kullanici.id).order_by(Odeme.olusturma_tarihi.desc()).all()
    return jsonify({"odemeler": [o.to_dict() for o in odemeler]})


# ---------------------------------------------------------------------------
# 3) ÜRÜN ARAMA (kredi düşen ana özellik)
# ---------------------------------------------------------------------------
@app.post("/api/urun-ara")
@giris_gerekli
def urun_ara():
    """Multipart/form-data ile 'foto' alanında ürün görseli bekler.
    Her başarılı çağrı 1 kredi düşürür."""
    kullanici = request.kullanici

    if kullanici.kredi_bakiye <= 0:
        return jsonify({"hata": "Kredi bakiyeniz yetersiz. Lütfen paket satın alın.",
                         "kredi_bakiye": kullanici.kredi_bakiye}), 402

    if "foto" not in request.files:
        return jsonify({"hata": "'foto' alanında bir görsel dosyası gönderin (multipart/form-data)."}), 400

    foto = request.files["foto"]
    if foto.filename == "":
        return jsonify({"hata": "Dosya seçilmedi."}), 400

    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)
    os.makedirs(app.config["REPORT_DIR"], exist_ok=True)

    dosya_adi = f"{uuid.uuid4()}_{foto.filename}"
    kayit_yolu = os.path.join(app.config["UPLOAD_DIR"], dosya_adi)
    foto.save(kayit_yolu)

    # --- Kredi önce mi düşülmeli sonra mı? ---
    # İşlem (ürün tanıma + arama + PDF) maliyetli olduğundan, krediyi
    # işlem BAŞARIYLA tamamlandıktan sonra düşüyoruz. Böylece bir hata
    # durumunda kullanıcı kredisini kaybetmez.
    try:
        urun = urun_otomasyon.urunu_tani(kayit_yolu)
        arama_terimi = urun.get("arama_terimi") or f"{urun.get('marka', '')} {urun.get('urun_adi', '')}"
        fiyatlar = urun_otomasyon.google_shopping_fiyatlari(arama_terimi)
        toptancilar = urun_otomasyon.toptanci_ara(arama_terimi)

        pdf_adi = f"{uuid.uuid4()}.pdf"
        pdf_yolu = os.path.join(app.config["REPORT_DIR"], pdf_adi)
        urun_otomasyon.pdf_rapor_olustur(urun, fiyatlar, toptancilar, kayit_yolu, pdf_yolu)
    except Exception as e:
        return jsonify({"hata": f"Analiz sırasında hata oluştu: {e}"}), 500

    # Kredi düş + geçmişe kaydet
    kullanici.kredi_bakiye -= 1
    gecmis = AramaGecmisi(
        kullanici_id=kullanici.id,
        urun_adi=f"{urun.get('marka', '')} {urun.get('urun_adi', '')}".strip(),
        pdf_yolu=pdf_yolu,
    )
    db.session.add(gecmis)
    db.session.commit()

    return jsonify({
        "mesaj": "Analiz tamamlandı.",
        "urun": urun,
        "ozet_fiyat_sayisi": len(fiyatlar),
        "toptanci_sayisi": len(toptancilar),
        "pdf_indirme_linki": f"/api/rapor/{pdf_adi}",
        "kalan_kredi": kullanici.kredi_bakiye,
    })


@app.get("/api/rapor/<dosya_adi>")
@giris_gerekli
def rapor_indir(dosya_adi):
    # NOT: Üretimde, bu raporun gerçekten istek atan kullanıcıya ait olup
    # olmadığını AramaGecmisi tablosundan da doğrulamanız önerilir.
    return send_from_directory(app.config["REPORT_DIR"], dosya_adi, as_attachment=True)


@app.get("/api/aramalarim")
@giris_gerekli
def aramalarim():
    kayitlar = AramaGecmisi.query.filter_by(kullanici_id=request.kullanici.id).order_by(
        AramaGecmisi.olusturma_tarihi.desc()).all()
    return jsonify({"aramalar": [k.to_dict() for k in kayitlar]})


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
