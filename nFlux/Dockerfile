FROM jupyter/scipy-notebook:python-3.11

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends p7zip-full \
    && rm -rf /var/lib/apt/lists/*
USER ${NB_UID}

WORKDIR /workspace

COPY --chown=${NB_UID}:${NB_GID} requirements.txt ./
COPY --chown=${NB_UID}:${NB_GID} pyproject.toml ./
COPY --chown=${NB_UID}:${NB_GID} setup.py ./
COPY --chown=${NB_UID}:${NB_GID} nFlux ./nFlux

RUN pip install --upgrade pip setuptools wheel \
    && pip install -r requirements.txt \
    && pip install . \
    && rm -f /opt/conda/share/jupyter/lab/extensions/dash-jupyterlab.tgz \
    && mkdir -p /home/jovyan/.jupyter/labconfig \
    && printf '{\n  "disabledExtensions": {\n    "@plotly/dash-jupyterlab": true\n  },\n  "buildCheck": false,\n  "buildAvailable": false\n}\n' > /home/jovyan/.jupyter/labconfig/page_config.json

EXPOSE 8888

CMD ["jupyter", "lab", "--ip=0.0.0.0", "--port=8888", "--no-browser"]
