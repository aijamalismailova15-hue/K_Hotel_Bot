# K Hotel — бот бронирования

## Запуск через GitHub и Railway
1. Распакуйте архив. На github.com: New repository → `k-hotel-bot` (Private).
2. Add file → Upload files → перетащите всё содержимое папки `K_Hotel_Bot` (не саму папку) → Commit changes.
3. railway.com → New Project → Deploy from GitHub repo → `k-hotel-bot`.
4. Variables: `BOT_TOKEN` (токен от @BotFather).
5. Откройте бота, отправьте `/id`, добавьте число в переменную `ADMIN_CHAT_ID` (несколько админов через запятую). Каждый админ должен нажать /start.
6. Добавьте к сервису Volume с Mount path `/data`, иначе фото, цены и заявки пропадут при обновлении.
7. Остановите старую копию бота: с одним токеном может работать только одна.

## Заполнение
/start → ⚙️ Админ-панель: фото, названия, цены, описания номеров, телефоны, WhatsApp (в формате 996...), адрес, ссылка на карту (https://...).

Часовой пояс: UTC+6, изменить можно переменной `UTC_OFFSET`.
