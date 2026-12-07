# ReelCut: kısa kliplerden otomatik Reels / TikTok / YouTube kurgusu

Bir Mac uygulaması. Klasöre 5-10 saniyelik kliplerini koyarsın. Program hepsini izler, en iyi anları seçer ve hikâye sırasını kurar. Her parçanın süresini, geçişleri ve gerekirse ağır çekimi/hızlandırmayı kendisi belirler. Kurgu iki seçime göre değişir.

## Kurulum (bir kere)

1. Klasörü Mac'te kalıcı bir yere koy, örneğin `Belgeler/ReelCut`.
2. Terminal'i aç, `bash ` yaz (sonda bir boşluk bırak), `kurulum.sh` dosyasını pencereye sürükle ve Enter'a bas. Betik ffmpeg'i ve program kütüphanelerini kurar, sonra klasörde **ReelCut.app** uygulamasını oluşturur. Birkaç dakika sürer.
3. API anahtarını kurulum sırasında girebilir ya da boş geçip sonra uygulamadaki **Ayarlar**'dan girebilirsin. Anahtarı console.anthropic.com adresindeki **API Keys** bölümünden alırsın. Anahtar olmadan da program çalışır, ama içeriği anlamadan basit bir kurgu yapar.
4. **ReelCut.app**'i Dock'a sürükleyip sabitleyebilirsin. İlk açılışta macOS uyarı verirse uygulamaya sağ tıklayıp **Aç**'ı seç.

Program klasörünü başka bir yere taşırsan kurulumu bir kez daha çalıştır, çünkü uygulama bulunduğu yeri kaydediyor.

## Kullanım

**ReelCut.app**'i aç. Soldaki adımları sırayla izlersin:

1. **Klipler:** Klasörü seç ya da pencereye sürükle. Kliplerin küçük resimleri; süre, 4K, HDR, 60fps ve dikey/yatay etiketleriyle görünür. Kurguya girmesini istemediğin kliplerin işaretini kaldır.
2. **Kurgu:** Platformu (birden çok seçilebilir), kurgu tipini, süreyi, kısa açıklamayı ve kaç farklı kurgu istediğini seçersin. Sık kullandığın ayarları **şablon** olarak kaydedebilirsin; örneğin "Kafe müşterim – Reels".
3. **Görüntü ve çıktı:** Kırpma şekli, kare hızı, kalite, codec, logo ve kapanış kartı, çıktı klasörü.
4. **Kuyruk:** Birden çok klasörü kendi ayarlarıyla sıraya koyup tek seferde çalıştırırsın.
5. **Sonuçlar:** Her kurgu kapağıyla birlikte bir kart olarak görünür. Kartta **Oynat**, **Düzenle**, **Finder'da göster**, **Raporu oku**, **Kapaklar** ve **Yeniden üret** düğmeleri var.

Alttaki **Kurguyu başlat** düğmesi işi hemen başlatır, **Kuyruğa ekle** düğmesi ise işi sıraya koyar. İlerleme çubuğu ve durum yazısı hangi aşamada olduğunu gösterir, **Kayıt** ayrıntıları açar, **Durdur** işi keser. Uygulama son ayarlarını ve klasörünü hatırlar.

Açıklama kutusu en güçlü ayardır, çünkü kurgu tipinin kurallarının önüne geçer. Örnekler:
- "Kadıköy kafemiz, sıcak atmosfer, latte art ile açılsın, logoyla bitsin"
- "3+1 daire, deniz manzarası vurgulansın"

Terminal'den kullanmak istersen (uygulamayla aynı motoru kullanır):
```
source .venv/bin/activate && source anahtar.env
python3 reelcut.py ~/Desktop/klipler -t yemek                         # Instagram Reels, yemek
python3 reelcut.py ~/Desktop/klipler -f tiktok -t aksiyon
python3 reelcut.py ~/Desktop/klipler -f youtube -t gezi -d 120 --4k
python3 reelcut.py ~/Desktop/klipler -t mekan -a 3 --haric IMG_4510.MOV   # 3 kurgu, bir klip hariç
python3 reelcut.py --help                                             # tüm seçenekler
```

## 1) Platform: kadraj, tempo ve süre

| Platform | Boyut | Varsayılan süre | Tempo |
|---|---|---|---|
| Instagram Reels | 1080×1920 | 30 sn | 1-2,5 sn'lik kesimler, estetik, döngüye giren bitiş |
| TikTok | 1080×1920 | 20 sn | En hızlısı, ilk saniyede hook, daha doğal/ham |
| YouTube Shorts | 1080×1920 | 30 sn | Reels gibi, biraz daha hikâye odaklı |
| YouTube | 1920×1080 (veya 4K) | 60 sn | Sakin: 2-5 sn'lik çekimler, giriş montajı, başı-ortası-sonu belli akış |
| Instagram kare | 1080×1080 | 30 sn | Reels gibi, biraz daha sakin |

## 2) Kurgu tipi: hikâye yapısı

| Tip | Giriş (hook) | Akış | Özellikleri |
|---|---|---|---|
| **Yemek / tarif** | Bitmiş tabak, peynir uzaması, sos dökülmesi | Malzeme → hazırlık (gerçek pişirme sırasıyla) → pişirme → tabaklama → kahraman tabak → ilk lokma | Yakın çekim öncelikli; dökülmede ağır çekim; hazırlıkta hızlı ritmik kesimler |
| **Mekân tanıtımı** | En atmosferik görüntü, imza ürün | Giriş/dış cephe → iç mekân → atmosfer/insanlar → detaylar → imza ürünler → tabela/logo | Sakin, şık tempo; yumuşak geçişler; dağınık kareler elenir |
| **Gezi / seyahat** | En nefes kesici manzara/an | Varış → genel planlar → keşif (yerlere göre gruplu) → gün batımı doruğu → sakin kapanış | Kaydırma geçişleri; yürüyüşte hızlandırma, suda ağır çekim |
| **Vlog / günlük** | Günün en ilginç/komik anı | Kronolojik gün akışı → öne çıkan an → akşam kapanışı | Yüzler ve konuşmalar öncelikli; rutinlerde hızlandırma |
| **Ürün tanıtımı** | Ürün iş başında, dönüşüm | Tanıtım/kutu açılışı → özellikler (her çekimde bir) → kullanım → sonuç → temiz ürün çekimi | Net, temiz yakın çekimler |
| **Etkinlik** (düğün, konser, parti) | Doruk an (ilk dans, konfeti) | Hazırlık/mekân → gelişler → yükselen enerji → doruk → duygusal kapanış | Enerji arttıkça hızlanan kesimler; flaş geçiş |
| **Spor / aksiyon / araba** | En uç an | Hazırlık → yükselen sahneler → ağır çekimde doruk → final | Çok hızlı kesimler, hareket uyumlu geçişler |
| **Emlak / ev turu** | En etkileyici özellik (manzara, teras) | Dış cephe → salon → mutfak → yatak odaları → banyo → özel alanlar → kapanış | Gerçek ziyaret sırası, uzun ve sabit çekimler, efekt yok |
| **Otomatik** | Yapay zekâ kliplere bakıp tipi kendisi seçer | | Rapor hangi tipi seçtiğini söyler |

Örneğin "Yemek + YouTube" ile "Yemek + TikTok" aynı hikâye yapısını kullanır ama tempoları çok farklıdır.

Bütün bu ayarlar `kurgu_tipleri.py` dosyasındadır. Tempo çarpanını, izinli geçişleri ve talimat metinlerini değiştirebilir, yeni tip de ekleyebilirsin.

## Ağır çekim / hızlandırma

- **Ağır çekim:** Sadece yüksek kare hızlı kliplerde yapılır. 60fps klipler yarı hıza, 120fps klipler dörtte bire kadar yavaşlatılabilir. 30fps kliplere ağır çekim uygulanmaz, çünkü takılır. Dökülme, sıçrama gibi anları iPhone'da **60fps** veya **Ağır Çekim** modunda çekersen program bunları kullanabilir.
- **Hızlandırma:** 4 kata kadar yapılır. Uzun yürüyüş, trafik, bulut gibi sahnelerde kullanılır.

## Çıktı ayarları: kare hızı, kalite, codec

| Ayar | Seçenekler | Ne zaman? |
|---|---|---|
| **Kare hızı** `--fps` | 24 · 25 · **30** · 50 · 60 · otomatik | 30 her platform için standart. 60'ı ancak kliplerin de 60fps ise seç, yoksa akıcılık artmaz (program bu durumda uyarır). 24 sinematik his verir. "Otomatik" kliplerin çoğunluğunun kare hızını kullanır. |
| **Kalite** `-k` | taslak · standart · **yuksek** · maksimum | Instagram ve YouTube videoyu yeniden sıkıştırır; "yüksek" bunun kaliteyi bozmasına karşı yeterli payı bırakır. "Taslak" hızlı önizleme içindir. |
| **Codec** `-c` | **h264** · hevc · prores | H.264 her yerde oynar. HEVC aynı kalitede yaklaşık %40 daha küçük dosya verir. ProRes 422 (.mov), Resolve'da montaj/renk için master dosyadır ve çok büyüktür. |
| **Çözünürlük** `--4k` | 1080p · 4K | YouTube'da 4K yükleme daha iyi bir sıkıştırma kalitesi alır. Kaynak klipler 4K ise kullan. |

Uygulamada bunlar **Görüntü ve çıktı** sayfasında. Terminal'den şöyle seçilir:
```
python3 reelcut.py ~/Desktop/klipler -t gezi --fps 60 -k maksimum
python3 reelcut.py ~/Desktop/klipler -f youtube --4k -c hevc
python3 reelcut.py --render .../plan.json --fps 24 -c prores    # aynı kurguyu farklı ayarla yeniden üret
```

Ağır çekim çıktı kare hızına göre belirlenir. 30fps çıktıda 60fps bir klip yarı hıza kadar yavaşlatılabilir. 60fps çıktıda ağır çekim için en az 120fps çekim gerekir.

## Aynı sahnenin tekrar çekimleri

Bir sahneyi birkaç kez çekip hepsini seçmeden klasöre atabilirsin. Program art arda çekilmiş ve birbirine çok benzeyen klipleri aynı sahne sayar. Bunu yaparken kadraj ve renk benzerliğine, çekim zamanına ve çekim sırasına bakar. Her sahneden en iyi çekimi seçer: en net, en iyi ışıklı ve yüz varsa yüzü olanı. Kurguya da her sahneden en fazla bir çekim girer. Bu bir kural olarak uygulanır; yapay zekâ aynı sahneden iki çekim seçse bile program fazlasını çıkarır.

- Yapay zekâ en iyi çekim yerine aynı sahnenin başka bir çekimini seçebilir, eğer o çekimde daha iyi bir an varsa.
- Aynı kişinin ya da yerin farklı bir kadrajı (geniş plan ve yakın plan gibi) ayrı sahne sayılır. Bunlar gruplanmaz, ikisi de kullanılabilir.
- Raporda "Aynı sahnenin tekrar çekimleri" bölümü hangi çekimlerin gruplandığını ve hangisinin kullanıldığını gösterir.
- Kapatmak istersen uygulamada **Klipler** sayfasındaki onay kutusunun işaretini kaldır (Terminal'de `--tum-cekimler`).

## Akıllı kırpma

Yatay bir klipten dikey video çıkarırken (ya da tersi) ortadan kırpmak, kenardaki kişiyi veya tabağı kadrajdan atabilir. Akıllı kırpma her karede ana konuyu bulur ve kadrajı onun üzerinde tutar. Konuyu bulurken üç şeye bakar: yüzler, görüntünün dikkat çeken bölgeleri ve hareket. Yapay zekâ da her parça için konunun nerede olduğunu söyler; ikisi birleştirilir.

- Konu yerinde duruyorsa kadraj sabit kalır, bu daha profesyonel görünür.
- Konu hareket ediyorsa kadraj onu yumuşakça takip eder. Kaydırma hızı sınırlıdır, bu yüzden sarsıntılı görünmez.
- Reels, TikTok, Shorts ve kare formatta varsayılan budur. YouTube'da varsayılan bulanık arka plandır.
- Kırpma bir parçada yanlış yere oturursa `plan.json` dosyasında o parçanın `focus_x` değerini değiştir (0 = sol, 0.5 = orta, 1 = sağ) ve `--render` ile yeniden üret.
- Seçenekler: `--fit akilli` (konuyu takip eder), `orta` (ortadan kırpar), `blur` (bulanık arka plan).

## Alternatif kurgular

Uygulamadaki **Kurgu → Alternatif kurgular** seçimiyle (Terminal'de `-a 3`) aynı kliplerden 3'e kadar gerçekten farklı kurgu çıkar:

| Versiyon | Ne farklı |
|---|---|
| **A_klasik** | Bu tip ve platform için en doğal kurgu |
| **B_dinamik** | Başka bir klible açılır, daha hızlı tempo, ağır çekim ve hızlandırma daha cesur kullanılır |
| **C_hikaye** | Farklı açılış ve kapanış (ör. en iyi an sona saklanır), daha sakin tempo, farklı klip seçimi |

Her versiyon kendi klasörüne yazılır ve kendi videosu, Resolve dosyası, kapakları ve raporu olur. Hepsinin özeti `karsilastirma.md` dosyasındadır. Yapay zekâ her versiyonu planlarken önceki versiyonları görür ve onları tekrar etmez. Klip görüntüleri yalnızca ilk istekte tam ücretle okunur, sonraki versiyonlar önbellekten çok daha ucuza okur.

## Kapak önerisi

Her kurgu için `kapak/` klasörüne 3 kapak adayı çıkar:

1. Yapay zekânın seçtiği kare. Seçilen anın yarım saniye çevresindeki en net kare kullanılır.
2. ve 3. Kurgudaki farklı kliplerin en net, iyi ışıklı karelerinden seçilir; yüz varsa öncelik verilir.

- Kapaklar platforma göre boyutlanır: dikey 1080×1920, kare 1080×1080, YouTube 1280×720 (YouTube küçük resim standardı). Konu akıllı kırpmayla kadrajda tutulur.
- Yazılı hâli (`_yazili.jpg`) yapay zekânın önerdiği kapak yazısını taşır. Yazı yüzlerin ve ana konunun üstüne gelmeyecek bantta durur. Dikeyde Instagram grid'inde kesilmeyen bölgeye yerleşir.
- `kapaklar_ozet.jpg` dosyası üç adayı yan yana gösterir.
- Yapay zekâ olmadan kapak yazısı oluşmaz; sadece yazısız kapaklar çıkar.

## Çıktılar

Dosyalar `ReelCut_<platform>_<tip>` klasörüne yazılır. Örneğin `ReelCut_reel_yemek` ya da `ReelCut_youtube_gezi`. Birden çok versiyon istendiyse bunların içinde `A_klasik/`, `B_dinamik/`, `C_hikaye/` klasörleri olur.

- **`<platform>.mp4`** (ProRes seçildiyse `.mov`): Yüklemeye hazır. Sessizdir, müziği sonra eklersin.
- **`<platform>.fcpxml`**: DaVinci Resolve timeline'ı. Aynı kurguyu orijinal kliplerle açar.
- **kapak/**: Kapak önerileri.
- **rapor.md**: Hangi tipin uygulandığı, her parçada ne olduğu, hız, neden seçildiği, atılan klipler, kapaklar, hook metni, açıklama/hashtag ve müzik (BPM) önerisi.
- **plan.json**: Düzenlenebilir kurgu planı.

## DaVinci Resolve'da açmak

1. **File → Import → Timeline…** yolunu izle ve `.fcpxml` dosyasını seç. "Automatically import source clips" seçeneği işaretli kalsın.
2. Timeline seçtiğin formatta gelir. Bulanık arka plan ve akıllı kırpma sadece MP4'te vardır; Resolve'da uymayan klipler siyah kenarlı ya da ortadan kırpılmış görünür. Resolve Studio'daki "Smart Reframe" benzer bir iş yapar. Ortadan kırpılmış görmek istersen **Project Settings → Image Scaling → Mismatched resolution** ayarını **"Scale full frame with crop"** yap.
3. Ağır çekim ve hızlandırma da timeline'a aktarılır. Bu kısım Resolve'da denenmedi; hızlar doğru gelmezse rapordaki "Hız" sütununa bakıp elle ayarlayabilirsin (klibe sağ tık → Change Clip Speed).
4. Kliplerin kendi sesleri A1 kanalında gelir. İstemiyorsan sustur ve müziğini ekle.

## Görsel düzenleyici

Sonuç kartındaki **Düzenle** düğmesi kurguyu görsel olarak açar:

- **Parça şeridi:** Bütün parçalar küçük resimleri, süreleri ve klip adlarıyla altta dizilir. Sürükleyerek sıralarsın; ⟿ işareti geçiş olan parçaları gösterir.
- **Kare önizleme:** Kaydırıcıyla seçili klibin içinde gezersin. Önizleme, videoda kullanılacak kadrajı (akıllı kırpma dahil) gösterir. İyi anı bulunca **Giriş = burası** ve **Çıkış = burası** ile kesim noktalarını ayarlarsın.
- **Çekim:** Parçayı aynı sahnenin başka bir çekimiyle tek tıkla değiştirirsin (★ en iyi bulunan çekim). **Başka klip…** ile klasördeki herhangi bir klibi seçebilirsin.
- **Hız:** Normal, hızlandırma ve 60fps üstü kliplerde ağır çekim.
- **Kadraj:** Otomatik konu takibi ya da sol–sağ kaydırıcıyla elle konum.
- **Geçiş:** Sonraki parçaya geçiş türü ve süresi.
- **Klip ekle, parçayı sil, sola/sağa taşı.**
- **Hızlı önizleme:** Yarım çözünürlükte birkaç saniyede bir taslak üretir ve oynatır; asıl dosyalara dokunmaz.
- **Kaydet ve üret:** Videoyu, Resolve dosyasını ve kapakları yeniden üretir. İlk düzenlemede orijinal plan `plan_orijinal.json` olarak yedeklenir.

Bütün bunlar yapay zekâyı tekrar çağırmadan yapılır.

## Logo ve kapanış kartı

**Görüntü ve çıktı → Marka** bölümünden ayarlanır. Ayarlar şablona kaydedilir, böylece her müşterin için hazır olur.

- **Logo:** Seçtiğin köşeye konur. Konumu sağ üst, sol üst, sağ alt ya da sol alt; boyutu video genişliğinin yüzdesi olarak ayarlanır. Dikey videolarda Instagram ve TikTok'un üst ve alt arayüz bantlarından uzak tutulur. Şeffaf PNG en iyi sonucu verir.
- **Kapanış kartı:** Son karenin bulanık hâli üzerinde ortada logo, altında başlık (işletme adı) ve alt satır (adres, telefon, @hesap) olur. Sona yumuşak geçişle eklenir. Logo kart başlayınca köşeden kalkar.
- Logo ve kapanış kartı sadece MP4'te vardır; Resolve timeline'ına aktarılmaz.
- Terminal'de: `--logo logo.png --logo-konum sag-ust --logo-boyut 14 --kapanis-baslik "Kafe Moda" --kapanis-alt "Moda Cad. 12 · @kafemoda"`

## Tek seferde çoklu platform

**Kurgu** sayfasında birden çok platform seçersen (örneğin Reels + TikTok + YouTube) bunların hepsi tek çalıştırmada çıkar:

- Klipler bir kez analiz edilir.
- Her platform kendi temposu, süresi ve kırpma varsayılanıyla ayrı kurgulanır. Dikey formatlarda akıllı kırpma, YouTube'da bulanık arka plan kullanılır.
- Klip görüntüleri yapay zekâya bir kez tam ücretle gönderilir. Diğer platformlar ve versiyonlar bunları önbellekten çok daha ucuza okur.
- 4K seçeneği sadece YouTube'a uygulanır.
- Her platform kendi klasörüne yazılır: `ReelCut_reel_mekan`, `ReelCut_youtube_mekan` gibi.
- Terminal'de: `-f reel,tiktok,youtube`

## İş kuyruğu

Birden çok klasörü sıraya koyup bırakabilirsin. Örneğin her müşteri ya da her gün için ayrı bir klasör.

1. Klasörü ve ayarları seç (şablon kullanabilirsin), alttaki **Kuyruğa ekle**'ye bas.
2. Diğer klasörler için tekrarla.
3. **Kuyruk** sayfasında **Kuyruğu başlat**'a bas.

İşler sırayla yapılır ve durumları (bekliyor, çalışıyor, bitti, hata) listede görünür. Bir iş hata verirse kuyruk sonraki işle devam eder. **Durdur** düğmesi hem çalışan işi hem kuyruğu durdurur. Kuyruk, uygulama kapanıp açılsa da kaybolmaz.

## Kurguyu değiştirip yeniden üretmek

En kolayı sonuç kartındaki **Düzenle** düğmesi (yukarıya bak). Dosya üzerinden yapmak istersen `plan.json` dosyasını aç. Parçaların yerini değiştirebilir, `src_in`/`src_out` saniyelerini, `speed` değerini (0.5 = ağır çekim, 2 = hızlı), `transition` alanını ve kırpma konumunu (`focus_x`/`focus_y`, 0-1) değiştirebilirsin. Kapak yazısını değiştirmek için `meta` → `cover` → `title` alanını düzenle. Sonra şunu çalıştır:
```
python3 reelcut.py --render ~/Desktop/klipler/ReelCut_reel_yemek/plan.json
python3 reelcut.py --render .../plan.json --format youtube    # aynı kurguyu yatay üret
```
Yapay zekâ tekrar çağrılmaz. Video, Resolve dosyası ve kapaklar yeniden üretilir.

## Notlar
- iPhone HDR (Dolby Vision) klipler normal renge çevrilir, bu yüzden soluk görünmezler.
- **Bellek:** 8 GB'lık Mac'lerde rahat çalışacak şekilde ayarlandı. Video parça parça üretilir ve sonra birleştirilir; analizde aynı anda işlenen klip sayısı Mac'in belleğine göre sınırlanır. 40 adet 4K HDR klip ve 40 parçalı bir kurgu ile ölçülen en yüksek kullanım yaklaşık 2 GB. Yüz bulma (OpenCV) bunun yalnızca yaklaşık 100 MB'ını kullanır. Çalışırken çok sekmeli bir tarayıcı veya Resolve açıksa kapatmak işi hızlandırır.
- Analizler gizli `.reelcut_cache` klasöründe saklanır. Aynı kliplerle farklı platform ve tipleri denemek hızlıdır.
- Yapay zekâ maliyeti: 40 klip için versiyon başına bir istek gider, tutarı genelde birkaç sent ile birkaç on sent arasındadır. Varsayılan model `claude-sonnet-5-5`'tir. Daha iyi kurgu için `--model claude-opus-5-5` kullanabilirsin.

## Açılış videosunu sen seç

Video hangi klibe başlasın istiyorsan **Klipler** sayfasında o klibe sağ tıkla (ya da çift tıkla) → **Açılış videosu yap**. Klibin üstünde turuncu **▶ AÇILIŞ** etiketi çıkar. Yapay zekâ kurguyu o açılıştan başlayarak kurar; alternatif kurgular da aynı açılışla başlar. Kaldırmak için aynı yerden **Açılışı kaldır**.

Hazır bir videoda açılışı değiştirmek için: Sonuçlar → **Düzenle** → alttaki şeritte parçayı seç → **⏮ Açılış yap** (ya da parçayı sürükleyip en başa bırak) → **Kaydet ve üret**. Bu yapay zekâya tekrar sormaz, ücretsizdir.

Komut satırında: `--acilis IMG_0906.MOV`

## Otomatik iyileştirme (kurgu cilası)

Program artık yapay zekâdan önce her klibi etiketletir (çekim türü, hareket, gündüz/gece, kişi var mı), sonra kurguyu bu etiketlere göre kurar. Ardından kendi kurallarıyla planı cilalar:

- **Ritim:** Yavaş kaydırma çekimlerinin en yavaşları 1,4–1,8 kat hızlanır; sabit çekimler kısa tutulur ve hafif yakınlaşma/uzaklaşma alır.
- **Sıra:** Benzer çekimler art arda gelmez, gündüz ve gece çekimleri ayrı bölümlerde toplanır.
- **Yön:** Art arda hep aynı yöne (ör. soldan sağa) dönen kaydırmalar dengelenir. İçinde insan, hareketli araç ya da akan su olmayan manzara çekimleri ters oynatılır; insanlı çekimler ters çevrilmez, onun yerine sırası değiştirilir. Düzenleyicide her parça için "Ters oynat" kutusu var.
- **Yakın plan:** 4K çekimlerde, geniş çekimler üst üste gelmesin diye yaklaşık her 3 parçadan biri görüntünün içinden yakın plan (detay) olarak kesilir. Kalite kaybı olmaz. Düzenleyicide "Yakınlık" ile değiştirilebilir (Geniş / ×1,4 / ×1,7 / Detay ×2). Kadrajın yeri "Konum" ayarından seçilir.
- **Hız rampası:** Hızlandırılan kaydırmaların bir kısmı sabit hız yerine normal başlar, ortada hızlanır, normal biter. Düzenleyicide "Hız rampası" kutusu var.
- **Hareket sırasında kesme:** Kaydırma çekimlerinde kameranın kalkıp durduğu anlar atılır; kesmeler hareketin içinde yapılır.
- **Ortam sesi:** Kliplerin kendi sesi videoda kalır. Parçalar arasında ses yumuşakça geçer, hızlandırılan parçalarda sesin perdesi bozulmaz. Instagram'da müzik eklerken "orijinal ses" seviyesini kısabilirsin. Kapatmak için: Görüntü ve çıktı → "Ortam sesini koru" kutusu, ya da komut satırında `--ses kapali`.
- **Döngü sonu (isteğe bağlı):** "Görüntü ve çıktı" sayfasındaki "Döngü sonu" kutusunu işaretlersen son çekim videonun ilk karesine erir, ses de sonda söner. Instagram başa sardığında atlama hissedilmez, video tekrar tekrar izlenir. Hazır bir sonuçta açmak için düzenleyicinin altındaki "Döngü sonu" kutusu → "Kaydet ve üret". Kapanış kartıyla birlikte kullanılamaz. Komut satırında: `--dongu` / `--dongusuz`.
- **Geçişler:** Çoğu düz kesme; yumuşak geçiş sadece yer değişiminde, karartma sadece gündüz→gece geçişinde.

Neler değiştiği `rapor.md` içinde "Programın kurguda yaptığı düzeltmeler" bölümünde yazar.

- Eski bir sonuca uygulamak için: **Sonuçlar → Önceki bir sonucu aç → Otomatik iyileştir** (yapay zekâ ücreti yok).
- Komut satırında: `--cila` (aç) / `--cilasiz` (kapat).
- Düzenleyicide her parça için **Hareket**: Yok / Hafif yakınlaş / Hafif uzaklaş.
