async (src) => {
    // Read through the browser, subject to CORS. Never proxy image URLs through the app server.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 4000);
    let objectUrl;
    try {
        const response = await fetch(src, {
            credentials: 'omit', referrerPolicy: 'no-referrer', signal: controller.signal,
        });
        if (!response.ok || !response.headers.get('content-type')?.match(/^image\//i)) return null;
        const reader = response.body.getReader();
        const parts = [];
        let bytes = 0;
        while (true) {
            const {value, done} = await reader.read();
            if (done) break;
            bytes += value.byteLength;
            if (bytes > 8 * 1024 * 1024) {
                await reader.cancel();
                return null;
            }
            parts.push(value);
        }
        objectUrl = URL.createObjectURL(new Blob(parts, {type: response.headers.get('content-type')}));
        const image = new Image();
        image.src = objectUrl;
        await image.decode();
        if (image.naturalWidth * image.naturalHeight > 24_000_000) return null;
        const canvas = document.createElement('canvas');
        const edge = Math.max(image.naturalWidth, image.naturalHeight);
        for (let limit = Math.min(edge, 1800); limit >= 1; limit = Math.floor(limit * .7)) {
            const scale = limit / edge;
            canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
            canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
            canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
            const png = canvas.toDataURL('image/png').split(',')[1];
            // Stay below the Socket.IO per-message limit.
            if (png && png.length <= 800_000) return png;
        }
        return null;
    } catch {
        return null;
    } finally {
        clearTimeout(timer);
        if (objectUrl) URL.revokeObjectURL(objectUrl);
    }
}
