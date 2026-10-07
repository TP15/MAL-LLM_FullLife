# Phase 1: Bauen der Website
FROM node:18-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build

# Phase 2: Ausliefern mit Nginx
FROM nginx:alpine
# Kopiere die gebauten Dateien aus Phase 1 (Vite nutzt den Ordner 'dist')
COPY --from=build /app/dist /usr/share/nginx/html
# Erstelle eine Konfiguration, damit Nginx auf Port 8080 hört (Cloud Run Standard)
RUN sed -i 's/listen       80;/listen       8080;/g' /etc/nginx/conf.d/default.conf
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
