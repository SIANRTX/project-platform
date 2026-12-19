FROM node:20-alpine AS frontend-build
WORKDIR /src
COPY package.json ./
RUN npm install
COPY . .
RUN npm run build:client

FROM nginx:1.27-alpine
COPY infra/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /src/ /usr/share/nginx/html/
EXPOSE 80
