# D0 aracının doğrulanması (26 Aralık 2026)
- Beklenen değerler: eski A0 aracı (`profile/instrument_a0.py`, ayrı ikili).
- t20'de ziyaret/sütun toplamları koşudan koşuya değişiyor. A0'ın kendi iki koşusu (`cpu-profile-a0`: ana ve `calibration/timers-only`) 1.536 okumanın 310'unda ziyaret, 321'inde sütun sayısında ayrılıyor; dilim sayıları eşit. t20'de D0 ile A0 karşılaştırması da bu yüzden kalıyor (969 satır farklı); bu bir geçiş kriteri değil.
- Kesin test, `-t 1`, chr22-384, aynı (original) indeks yolu (`t1/`): 384 okuma x 5 sayı = 1.920 karşılaştırma, 0 fark, iki tekrar.
- Negatif: tek sütun sayısı değiştirilen ve bir iş satırı silinen kopyalar testte kalıyor.
- İlk derleme kayıt dosyasını bozuyordu (`broken-writer/NOTE.txt`), kullanılmadı.
- full-339 ve genome-4000 profilleri PCIe Gen1'deyken koştu (`PCIE_NOTE.txt`); yalnız hizalama aşaması kullanılır.
