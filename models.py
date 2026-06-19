# -*- coding: utf-8 -*-
"""SQLAlchemy modelleri: Kullanıcı, Paket, Ödeme, Arama Geçmişi."""

from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

# Paket tanımları: kod -> (arama_hakki, fiyat_tl)
PAKETLER = {
    "paket_20": {"arama_hakki": 20, "fiyat_tl": 1000},
    "paket_50": {"arama_hakki": 50, "fiyat_tl": 3000},
    "paket_100": {"arama_hakki": 100, "fiyat_tl": 5000},
}


class Kullanici(db.Model):
    __tablename__ = "kullanicilar"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    sifre_hash = db.Column(db.String(255), nullable=False)
    ad_soyad = db.Column(db.String(255))
    kredi_bakiye = db.Column(db.Integer, default=0, nullable=False)  # kalan arama hakkı
    olusturma_tarihi = db.Column(db.DateTime, default=datetime.utcnow)

    def sifre_belirle(self, sifre: str):
        self.sifre_hash = generate_password_hash(sifre)

    def sifre_dogrula(self, sifre: str) -> bool:
        return check_password_hash(self.sifre_hash, sifre)

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "ad_soyad": self.ad_soyad,
            "kredi_bakiye": self.kredi_bakiye,
            "olusturma_tarihi": self.olusturma_tarihi.isoformat(),
        }


class Odeme(db.Model):
    __tablename__ = "odemeler"

    id = db.Column(db.Integer, primary_key=True)
    kullanici_id = db.Column(db.Integer, db.ForeignKey("kullanicilar.id"), nullable=False)
    paket_kodu = db.Column(db.String(50), nullable=False)
    tutar_tl = db.Column(db.Float, nullable=False)
    arama_hakki = db.Column(db.Integer, nullable=False)
    iyzico_conversation_id = db.Column(db.String(100), index=True)
    iyzico_payment_id = db.Column(db.String(100))
    durum = db.Column(db.String(20), default="beklemede")  # beklemede / basarili / basarisiz
    olusturma_tarihi = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "paket_kodu": self.paket_kodu,
            "tutar_tl": self.tutar_tl,
            "arama_hakki": self.arama_hakki,
            "durum": self.durum,
            "olusturma_tarihi": self.olusturma_tarihi.isoformat(),
        }


class AramaGecmisi(db.Model):
    __tablename__ = "arama_gecmisi"

    id = db.Column(db.Integer, primary_key=True)
    kullanici_id = db.Column(db.Integer, db.ForeignKey("kullanicilar.id"), nullable=False)
    urun_adi = db.Column(db.String(255))
    pdf_yolu = db.Column(db.String(500))
    olusturma_tarihi = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "urun_adi": self.urun_adi,
            "pdf_yolu": self.pdf_yolu,
            "olusturma_tarihi": self.olusturma_tarihi.isoformat(),
        }
