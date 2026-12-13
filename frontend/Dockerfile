FROM nginx:1.27-alpine
COPY . /usr/share/nginx/html
# In Docker the API runs on port 8000 of the same host.
RUN printf 'window.APP_CONFIG = { API_BASE: "http://localhost:8000" };\n' > /usr/share/nginx/html/assets/js/config.js
EXPOSE 80
