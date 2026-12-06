FROM python:3.11-slim
RUN groupadd --gid 10001 tfex \
    && useradd --uid 10001 --gid 10001 --no-create-home tfex \
    && install -d -o tfex -g tfex /artifacts
WORKDIR /app
COPY tfex ./tfex
ENV PYTHONDONTWRITEBYTECODE=1
ENV TFEX_ARTIFACTS=/artifacts
USER tfex
ENTRYPOINT ["python", "-m", "tfex"]
CMD ["demo", "--output", "/artifacts/demo"]
