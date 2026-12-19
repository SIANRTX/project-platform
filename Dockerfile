FROM node:20-alpine AS frontend-build
WORKDIR /src
COPY package.json ./
RUN npm install
COPY . .
ARG PUBLIC_API_BASE=""
RUN npm run build:client && sed -i "s|<meta name=\"api-base\" content=\"\">|<meta name=\"api-base\" content=\"${PUBLIC_API_BASE}\">|" index.html

FROM nginx:1.27-alpine
COPY infra/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /src/ /usr/share/nginx/html/
EXPOSE 80
