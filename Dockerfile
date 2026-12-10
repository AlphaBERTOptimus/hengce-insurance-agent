# 衡策 — 线上部署改为自助网站（登录、定价、问答、测算、运营页）
FROM python:3.12-slim

WORKDIR /srv/local-test
COPY local-test/ ./

# Render 注入 PORT。有 PORT 时监听 0.0.0.0，本机没有 PORT 时仍只监听 127.0.0.1
# 家庭缺口工作台的 PDF 需要中文字体和 fpdf2。其余接口仍不依赖它们启动。
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-wqy-microhei \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "fpdf2>=2.8"
ENV PORT=8000
EXPOSE 8000
CMD ["python", "server.py"]
