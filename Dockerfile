FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    READLINK_DATA=/var/lib/readlink

RUN apt-get update \
    && apt-get install -y --no-install-recommends espeak-ng tesseract-ocr tesseract-ocr-eng tesseract-ocr-rus \
       tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa tesseract-ocr-ita tesseract-ocr-por \
       tesseract-ocr-ara tesseract-ocr-kat \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --user-group --no-create-home readlink \
    && install -d -o readlink -g readlink /var/lib/readlink

# Prefer Tesseract's higher-accuracy Armenian model for printed text.
RUN python -c 'from urllib.request import urlretrieve; urlretrieve("https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/4.1.0/hye.traineddata", "/tmp/hye.traineddata")' \
    && echo "ca46afdca95b5436e9510fd2fc59aff45c306132433a4267eed2bd422cdd29f4  /tmp/hye.traineddata" | sha256sum -c \
    && install -m 0644 /tmp/hye.traineddata /usr/share/tesseract-ocr/5/tessdata/hye.traineddata \
    && rm /tmp/hye.traineddata

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . ./

USER readlink
EXPOSE 8000
ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["uvicorn", "config.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "8192"]
