from flask import Flask, render_template, request, redirect, url_for, flash
import psycopg2
import psycopg2.extras
from datetime import date, datetime

app = Flask(__name__)
app.secret_key = 'kutuphane_gizli_anahtar_2026'

DB_CONFIG = {
    'host': 'localhost',
    'port': 5432,
    'dbname': 'kutuphane_db',
    'user': 'postgres',
    'password': 'postgres123'
}

def get_db():
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = False
    return conn

def query(sql, params=None, fetch='all'):
    conn = get_db()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql, params)
        if fetch == 'all':
            result = cur.fetchall()
        elif fetch == 'one':
            result = cur.fetchone()
        else:
            result = None
        conn.commit()
        return result
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def execute(sql, params=None):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

@app.context_processor
def inject_globals():
    return {
        'now': datetime.now(),
        'today': date.today(),
        'today_str': date.today().strftime('%Y-%m-%d'),
        'enumerate': enumerate
    }

# ══════════════════════════════════════════════════
# DASHBOARD
# ══════════════════════════════════════════════════
@app.route('/')
def index():
    stats = {}
    try:
        stats['toplam_materyal']      = query("SELECT COUNT(*) as s FROM materyal", fetch='one')['s']
        stats['toplam_uye']           = query("SELECT COUNT(*) as s FROM uye WHERE aktif=TRUE", fetch='one')['s']
        stats['aktif_odunc']          = query("SELECT COUNT(*) as s FROM odunc WHERE durum IN ('aktif','gecikti')", fetch='one')['s']
        stats['gecikme_sayisi']       = query("SELECT COUNT(*) as s FROM odunc WHERE durum='gecikti'", fetch='one')['s']
        stats['odenmemis_ceza']       = query("SELECT COALESCE(SUM(tutar),0) as s FROM ceza WHERE odendi=FALSE", fetch='one')['s']
        stats['bekleyen_rezervasyon'] = query("SELECT COUNT(*) as s FROM rezervasyon WHERE durum='bekliyor'", fetch='one')['s']

        son_oduncler = query("""
            SELECT u.ad_soyad, m.baslik, o.odunc_tarihi, o.iade_tarihi, o.durum
            FROM odunc o
            JOIN uye u ON o.uye_id=u.uye_id
            JOIN materyal m ON o.materyal_id=m.materyal_id
            ORDER BY o.odunc_tarihi DESC LIMIT 8
        """)
        populer = query("""
            SELECT m.baslik, COUNT(o.odunc_id) as sayi
            FROM materyal m
            LEFT JOIN odunc o ON m.materyal_id=o.materyal_id
            GROUP BY m.materyal_id, m.baslik
            ORDER BY sayi DESC LIMIT 5
        """)
    except Exception as e:
        flash(f'Veritabanı bağlantı hatası: {e}', 'danger')
        son_oduncler = []
        populer = []
    return render_template('index.html', stats=stats, son_oduncler=son_oduncler, populer=populer)

# ══════════════════════════════════════════════════
# KATALOG
# ══════════════════════════════════════════════════
@app.route('/katalog')
def katalog():
    arama = request.args.get('arama', '')
    tur   = request.args.get('tur', '')
    try:
        sql = """
            SELECT m.materyal_id, m.baslik, m.isbn, m.tur, m.yayin_yili,
                   m.mevcut_adet, m.toplam_adet, m.dil,
                   STRING_AGG(DISTINCT y.ad_soyad, ', ') AS yazarlar,
                   STRING_AGG(DISTINCT k.ad, ', ')       AS kategoriler
            FROM materyal m
            LEFT JOIN materyal_yazar my ON m.materyal_id=my.materyal_id
            LEFT JOIN yazar y ON my.yazar_id=y.yazar_id
            LEFT JOIN materyal_kategori mk ON m.materyal_id=mk.materyal_id
            LEFT JOIN kategori k ON mk.kategori_id=k.kategori_id
            WHERE 1=1
        """
        params = []
        if arama:
            sql += " AND (LOWER(m.baslik) LIKE %s OR LOWER(y.ad_soyad) LIKE %s)"
            params += [f'%{arama.lower()}%', f'%{arama.lower()}%']
        if tur:
            sql += " AND m.tur=%s"
            params.append(tur)
        sql += " GROUP BY m.materyal_id ORDER BY m.baslik"
        materyaller = query(sql, params)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        materyaller = []
    return render_template('katalog.html', materyaller=materyaller, arama=arama, tur=tur)

@app.route('/materyal/<int:mid>')
def materyal_detay(mid):
    try:
        m = query("""
            SELECT m.*, STRING_AGG(DISTINCT y.ad_soyad, ', ') AS yazarlar,
                   STRING_AGG(DISTINCT k.ad, ', ') AS kategoriler
            FROM materyal m
            LEFT JOIN materyal_yazar my ON m.materyal_id=my.materyal_id
            LEFT JOIN yazar y ON my.yazar_id=y.yazar_id
            LEFT JOIN materyal_kategori mk ON m.materyal_id=mk.materyal_id
            LEFT JOIN kategori k ON mk.kategori_id=k.kategori_id
            WHERE m.materyal_id=%s GROUP BY m.materyal_id
        """, (mid,), fetch='one')
        dijital = query("SELECT * FROM dijital_icerik WHERE materyal_id=%s", (mid,), fetch='one')
        odunc_gecmis = query("""
            SELECT u.ad_soyad, o.odunc_tarihi, o.iade_tarihi, o.gercek_iade, o.durum
            FROM odunc o JOIN uye u ON o.uye_id=u.uye_id
            WHERE o.materyal_id=%s ORDER BY o.odunc_tarihi DESC LIMIT 10
        """, (mid,))
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        return redirect(url_for('katalog'))
    return render_template('materyal_detay.html', m=m, dijital=dijital, odunc_gecmis=odunc_gecmis)

# ══════════════════════════════════════════════════
# ÜYE YÖNETİMİ
# ══════════════════════════════════════════════════
@app.route('/uyeler')
def uyeler():
    arama = request.args.get('arama', '')
    try:
        sql = """
            SELECT u.*,
                   COUNT(CASE WHEN o.durum IN ('aktif','gecikti') THEN 1 END) AS aktif_odunc,
                   COALESCE(SUM(CASE WHEN c.odendi=FALSE THEN c.tutar END), 0) AS odenmemis_ceza
            FROM uye u
            LEFT JOIN odunc o ON u.uye_id=o.uye_id
            LEFT JOIN ceza c ON o.odunc_id=c.odunc_id
            WHERE 1=1
        """
        params = []
        if arama:
            sql += " AND (LOWER(u.ad_soyad) LIKE %s OR LOWER(u.email) LIKE %s)"
            params += [f'%{arama.lower()}%', f'%{arama.lower()}%']
        sql += " GROUP BY u.uye_id ORDER BY u.ad_soyad"
        uyeler_list = query(sql, params)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        uyeler_list = []
    return render_template('uyeler.html', uyeler=uyeler_list, arama=arama)

@app.route('/uye/<int:uid>')
def uye_detay(uid):
    try:
        uye = query("SELECT * FROM uye WHERE uye_id=%s", (uid,), fetch='one')
        if not uye:
            flash('Üye bulunamadı.', 'danger')
            return redirect(url_for('uyeler'))
        oduncler = query("""
            SELECT m.baslik, o.odunc_tarihi, o.iade_tarihi, o.gercek_iade, o.durum,
                   c.tutar, c.odendi
            FROM odunc o
            JOIN materyal m ON o.materyal_id=m.materyal_id
            LEFT JOIN ceza c ON o.odunc_id=c.odunc_id
            WHERE o.uye_id=%s ORDER BY o.odunc_tarihi DESC
        """, (uid,))
        rezervasyonlar = query("""
            SELECT m.baslik, r.talep_tarihi, r.son_gecerlilik, r.durum
            FROM rezervasyon r JOIN materyal m ON r.materyal_id=m.materyal_id
            WHERE r.uye_id=%s ORDER BY r.talep_tarihi DESC
        """, (uid,))
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        return redirect(url_for('uyeler'))
    return render_template('uye_detay.html', uye=uye, oduncler=oduncler, rezervasyonlar=rezervasyonlar)

@app.route('/uye/ekle', methods=['GET','POST'])
def uye_ekle():
    if request.method == 'POST':
        try:
            execute("""
                INSERT INTO uye (ad_soyad, email, telefon, uyelik_tarihi, bitis_tarihi, uyelik_turu)
                VALUES (%s,%s,%s,%s,%s,%s)
            """, (request.form['ad_soyad'], request.form['email'],
                  request.form.get('telefon') or None,
                  request.form['uyelik_tarihi'], request.form['bitis_tarihi'],
                  request.form['uyelik_turu']))
            flash('Üye başarıyla eklendi!', 'success')
            return redirect(url_for('uyeler'))
        except Exception as e:
            flash(f'Hata: {e}', 'danger')
    return render_template('uye_ekle.html')

# ══════════════════════════════════════════════════
# ÖDÜNÇ
# ══════════════════════════════════════════════════
@app.route('/oduncler')
def oduncler():
    durum = request.args.get('durum', '')
    try:
        sql = """
            SELECT o.odunc_id, u.ad_soyad, m.baslik, o.odunc_tarihi,
                   o.iade_tarihi, o.gercek_iade, o.durum,
                   CASE WHEN o.gercek_iade IS NULL AND o.iade_tarihi < CURRENT_DATE
                        THEN CURRENT_DATE - o.iade_tarihi ELSE 0 END AS gecikme_gun
            FROM odunc o
            JOIN uye u ON o.uye_id=u.uye_id
            JOIN materyal m ON o.materyal_id=m.materyal_id
            WHERE 1=1
        """
        params = []
        if durum:
            sql += " AND o.durum=%s"
            params.append(durum)
        sql += " ORDER BY o.odunc_tarihi DESC"
        odunc_list = query(sql, params)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        odunc_list = []
    return render_template('oduncler.html', oduncler=odunc_list, durum=durum)

@app.route('/odunc/ver', methods=['GET','POST'])
def odunc_ver():
    try:
        uyeler_list = query("SELECT uye_id, ad_soyad FROM uye WHERE aktif=TRUE AND bitis_tarihi > CURRENT_DATE ORDER BY ad_soyad")
        materyaller = query("SELECT materyal_id, baslik, mevcut_adet FROM materyal WHERE mevcut_adet>0 ORDER BY baslik")
        personeller = query("SELECT personel_id, ad_soyad FROM personel WHERE aktif=TRUE ORDER BY ad_soyad")
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        uyeler_list = materyaller = personeller = []

    if request.method == 'POST':
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("CALL sp_odunc_ver(%s,%s,%s,%s)",
                (request.form['uye_id'], request.form['materyal_id'],
                 request.form['personel_id'], int(request.form.get('sure_gun', 14))))
            conn.commit()
            conn.close()
            flash('Ödünç işlemi başarıyla tamamlandı!', 'success')
            return redirect(url_for('oduncler'))
        except Exception as e:
            flash(f'Hata: {e}', 'danger')
    return render_template('odunc_ver.html', uyeler=uyeler_list, materyaller=materyaller, personeller=personeller)

@app.route('/odunc/iade/<int:oid>', methods=['POST'])
def odunc_iade(oid):
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("CALL sp_iade_al(%s,%s)", (oid, 3.00))
        conn.commit()
        conn.close()
        flash('İade işlemi başarıyla tamamlandı!', 'success')
    except Exception as e:
        flash(f'İade hatası: {e}', 'danger')
    return redirect(url_for('oduncler'))

# ══════════════════════════════════════════════════
# REZERVASYON
# ══════════════════════════════════════════════════
@app.route('/rezervasyonlar')
def rezervasyonlar():
    try:
        rezerv = query("""
            SELECT r.rezervasyon_id, u.ad_soyad, m.baslik,
                   r.talep_tarihi, r.son_gecerlilik, r.durum
            FROM rezervasyon r
            JOIN uye u ON r.uye_id=u.uye_id
            JOIN materyal m ON r.materyal_id=m.materyal_id
            ORDER BY r.talep_tarihi DESC
        """)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        rezerv = []
    return render_template('rezervasyonlar.html', rezervasyonlar=rezerv)

@app.route('/rezervasyon/ekle', methods=['GET','POST'])
def rezervasyon_ekle():
    try:
        uyeler_list = query("SELECT uye_id, ad_soyad FROM uye WHERE aktif=TRUE ORDER BY ad_soyad")
        materyaller = query("SELECT materyal_id, baslik FROM materyal ORDER BY baslik")
    except:
        uyeler_list = materyaller = []
    if request.method == 'POST':
        try:
            execute("""
                INSERT INTO rezervasyon (uye_id, materyal_id, son_gecerlilik)
                VALUES (%s,%s,%s)
            """, (request.form['uye_id'], request.form['materyal_id'], request.form['son_gecerlilik']))
            flash('Rezervasyon başarıyla oluşturuldu!', 'success')
            return redirect(url_for('rezervasyonlar'))
        except Exception as e:
            flash(f'Hata: {e}', 'danger')
    return render_template('rezervasyon_ekle.html', uyeler=uyeler_list, materyaller=materyaller)

@app.route('/rezervasyon/iptal/<int:rid>', methods=['POST'])
def rezervasyon_iptal(rid):
    try:
        execute("UPDATE rezervasyon SET durum='iptal' WHERE rezervasyon_id=%s", (rid,))
        flash('Rezervasyon iptal edildi.', 'warning')
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
    return redirect(url_for('rezervasyonlar'))

# ══════════════════════════════════════════════════
# CEZA
# ══════════════════════════════════════════════════
@app.route('/cezalar')
def cezalar():
    try:
        ceza_list = query("""
            SELECT c.ceza_id, u.ad_soyad, m.baslik,
                   o.odunc_tarihi, o.iade_tarihi, o.gercek_iade,
                   CASE WHEN o.gercek_iade IS NOT NULL
                        THEN o.gercek_iade - o.iade_tarihi ELSE NULL END AS gecikme_gun,
                   c.tutar, c.odendi, c.odeme_tarihi
            FROM ceza c
            JOIN odunc o ON c.odunc_id=o.odunc_id
            JOIN uye u ON o.uye_id=u.uye_id
            JOIN materyal m ON o.materyal_id=m.materyal_id
            ORDER BY c.odendi ASC, c.olusturma_tarihi DESC
        """)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        ceza_list = []
    return render_template('cezalar.html', cezalar=ceza_list)

@app.route('/ceza/ode/<int:cid>', methods=['POST'])
def ceza_ode(cid):
    try:
        execute("UPDATE ceza SET odendi=TRUE, odeme_tarihi=CURRENT_DATE WHERE ceza_id=%s", (cid,))
        flash('Ceza ödendi olarak işaretlendi!', 'success')
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
    return redirect(url_for('cezalar'))

# ══════════════════════════════════════════════════
# PERSONEL
# ══════════════════════════════════════════════════
@app.route('/personel')
def personel():
    try:
        personel_list = query("""
            SELECT p.*, COUNT(o.odunc_id) AS islem_sayisi
            FROM personel p
            LEFT JOIN odunc o ON p.personel_id=o.personel_id
            GROUP BY p.personel_id ORDER BY p.ad_soyad
        """)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        personel_list = []
    return render_template('personel.html', personel_list=personel_list)

# ══════════════════════════════════════════════════
# İSTATİSTİK
# ══════════════════════════════════════════════════
@app.route('/istatistik')
def istatistik():
    try:
        aylik = query("""
            SELECT TO_CHAR(DATE_TRUNC('month', odunc_tarihi), 'YYYY-MM') AS ay,
                   COUNT(*) AS sayi
            FROM odunc
            GROUP BY DATE_TRUNC('month', odunc_tarihi)
            ORDER BY ay DESC LIMIT 12
        """)
        aylik = list(reversed(aylik)) if aylik else []
        tur_dagilim    = query("SELECT tur, COUNT(*) AS sayi FROM materyal GROUP BY tur ORDER BY sayi DESC")
        uyelik_dagilim = query("SELECT uyelik_turu, COUNT(*) AS sayi FROM uye GROUP BY uyelik_turu")
        en_aktif_uyeler = query("""
            SELECT u.ad_soyad, COUNT(o.odunc_id) AS odunc_sayisi
            FROM uye u LEFT JOIN odunc o ON u.uye_id=o.uye_id
            GROUP BY u.uye_id, u.ad_soyad ORDER BY odunc_sayisi DESC LIMIT 10
        """)
        en_populer = query("""
            SELECT m.baslik, COUNT(o.odunc_id) AS sayi
            FROM materyal m LEFT JOIN odunc o ON m.materyal_id=o.materyal_id
            GROUP BY m.materyal_id, m.baslik ORDER BY sayi DESC LIMIT 10
        """)
        kategori_stats = query("""
            SELECT k.ad, COUNT(mk.materyal_id) AS sayi
            FROM kategori k
            LEFT JOIN materyal_kategori mk ON k.kategori_id=mk.kategori_id
            WHERE k.ust_kategori_id IS NULL
            GROUP BY k.kategori_id, k.ad ORDER BY sayi DESC
        """)
        odunc_stats = query("""
            SELECT durum, COUNT(*) AS sayi FROM odunc GROUP BY durum
        """)
    except Exception as e:
        flash(f'Hata: {e}', 'danger')
        aylik = tur_dagilim = uyelik_dagilim = en_aktif_uyeler = en_populer = kategori_stats = odunc_stats = []

    return render_template('istatistik.html',
        aylik=aylik, tur_dagilim=tur_dagilim,
        uyelik_dagilim=uyelik_dagilim, en_aktif_uyeler=en_aktif_uyeler,
        en_populer=en_populer, kategori_stats=kategori_stats, odunc_stats=odunc_stats)

if __name__ == '__main__':
    app.run(debug=True, port=5000)
