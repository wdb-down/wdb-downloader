// Memuat settingan saat halaman pengaturan dibuka
document.addEventListener('DOMContentLoaded', function() {
    chrome.storage.sync.get({
        // Default ekstensi layaknya IDM/XDM
        allowed_exts: 'm3u8, mp4, mkv, webm, ts, mp3, m4a, flac, wav, zip, rar, 7z, iso, pdf, exe, apk, tar, gz'
    }, function(items) {
        document.getElementById('exts').value = items.allowed_exts;
    });
});

// Menyimpan settingan saat tombol diklik
document.getElementById('save').addEventListener('click', function() {
    let exts = document.getElementById('exts').value;
    chrome.storage.sync.set({
        allowed_exts: exts
    }, function() {
        let status = document.getElementById('status');
        status.textContent = '✅ Pengaturan berhasil disimpan secara permanen!';
        setTimeout(function() { status.textContent = ''; }, 3000);
    });
});