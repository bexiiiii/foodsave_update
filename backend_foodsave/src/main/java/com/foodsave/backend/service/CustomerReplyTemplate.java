package com.foodsave.backend.service;

import com.foodsave.backend.domain.enums.DeliveryType;
import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.OrderItem;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.User;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * The message support sends a customer after a pickup booking, filled only from the order and
 * the store card. A line whose data is missing is left out: nothing is guessed.
 * Managers get it inside the "Новая бронь" notification, ready to copy, plus a button that opens
 * a chat with the customer's phone number.
 */
final class CustomerReplyTemplate {

    // Astana city box, the same as the channel publisher uses for 2GIS links.
    private static final double LAT_MIN = 50.95, LAT_MAX = 51.35, LON_MIN = 71.15, LON_MAX = 71.75;

    private CustomerReplyTemplate() {
    }

    /** Null for courier orders and orders without a store: the template is for pickup only. */
    static String build(Order order) {
        Store store = order == null ? null : order.getStore();
        if (store == null || isCourier(order)) {
            return null;
        }
        List<String> lines = new ArrayList<>();
        String name = firstName(order.getUser());
        lines.add("Здравствуйте" + (name.isEmpty() ? "" : ", " + name) + "!");
        String what = items(order);
        String storeName = trim(store.getName());
        lines.add("Вы забронировали " + (what.isEmpty() ? "бокс" : what)
                + (storeName.isEmpty() ? "" : " в «" + storeName + "»") + " 💚");
        lines.add("");
        if (!trim(store.getAddress()).isEmpty()) {
            lines.add("Адрес: " + trim(store.getAddress()));
        }
        if (!trim(store.getPickupInstructions()).isEmpty()) {
            lines.add("Как найти: " + trim(store.getPickupInstructions()));
        }
        String gis = twoGisUrl(store);
        if (gis != null) {
            lines.add("2ГИС: " + gis);
        }
        if (!hhmm(store.getClosingHours()).isEmpty()) {
            lines.add("Забрать до: " + hhmm(store.getClosingHours()));
        }
        String phone = trim(store.getPhone());
        if (!phone.isEmpty()) {
            lines.add("");
            lines.add("Номер для связи с продавцом: " + phone + ". Пожалуйста, позвоните, когда будете "
                    + "подходить, и скажите, что вы от FoodSave 💚");
        }
        return String.join("\n", lines).trim();
    }

    /**
     * Extra lines for the confirmation a Telegram-linked customer gets automatically after booking
     * (HTML, every value escaped). Null for courier orders or when there is nothing to add.
     * withAddress / withTime: the confirmation does not show the address / pickup time itself.
     */
    static String pickupBlockHtml(Order order, boolean withAddress, boolean withTime) {
        Store store = order == null ? null : order.getStore();
        if (store == null || isCourier(order)) {
            return null;
        }
        List<String> lines = new ArrayList<>();
        if (withAddress && !trim(store.getAddress()).isEmpty()) {
            lines.add("Адрес: " + esc(trim(store.getAddress())));
        }
        if (!trim(store.getPickupInstructions()).isEmpty()) {
            lines.add("Как найти: " + esc(trim(store.getPickupInstructions())));
        }
        String gis = twoGisUrl(store);
        if (gis != null) {
            lines.add("📍 <a href=\"" + esc(gis) + "\">Открыть в 2ГИС</a>");
        }
        if (withTime && !hhmm(store.getClosingHours()).isEmpty()) {
            lines.add("Забрать до: " + esc(hhmm(store.getClosingHours())));
        }
        String phone = trim(store.getPhone());
        if (!phone.isEmpty()) {
            lines.add("Номер продавца: " + esc(phone) + ". Позвоните, когда будете подходить, и скажите, "
                    + "что вы от FoodSave 💚");
        }
        if (lines.isEmpty()) {
            return null;
        }
        return "\n\n<b>Как забрать</b>\n" + String.join("\n", lines);
    }

    /** What the automatic pickup block tells the customer, for the managers' note. Empty: nothing useful. */
    static List<String> autoSentParts(Order order) {
        List<String> parts = new ArrayList<>();
        Store store = order == null ? null : order.getStore();
        if (store == null || isCourier(order)) {
            return parts;
        }
        if (!trim(store.getPickupInstructions()).isEmpty()) {
            parts.add("как найти");
        }
        if (twoGisUrl(store) != null) {
            parts.add("2ГИС");
        }
        if (!trim(store.getPhone()).isEmpty()) {
            parts.add("номер продавца");
        }
        return parts;
    }

    /**
     * Courier when marked so, or when the type is missing (app orders do not store it) and the
     * delivery address is not the store's own address. Unknown is treated as courier: no pickup text.
     */
    static boolean isCourier(Order order) {
        if (order.getDeliveryType() == DeliveryType.COURIER) {
            return true;
        }
        if (order.getDeliveryType() == DeliveryType.PICKUP) {
            return false;
        }
        String to = trim(order.getDeliveryAddress());
        String store = order.getStore() == null ? "" : trim(order.getStore().getAddress());
        return !to.isEmpty() && !to.equalsIgnoreCase(store);
    }

    /** "18:00:00" -> "18:00"; anything else as typed. */
    static String hhmm(String value) {
        String v = trim(value);
        return v.matches("\\d{1,2}:\\d{2}:\\d{2}") ? v.substring(0, v.length() - 3) : v;
    }

    static String esc(String value) {
        return value == null ? "" : value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("\"", "&quot;");
    }

    /** Telegram copies at most 256 characters with a copy_text button. */
    static final int COPY_LIMIT = 256;

    /**
     * Short answers support sends most often, by button label. Tapping the button copies the text;
     * nothing is sent by itself. Texts longer than Telegram allows fall back to "бокс" instead of the
     * box names, and are dropped if still too long.
     */
    static Map<String, String> quickReplies(Order order) {
        Map<String, String> out = new LinkedHashMap<>();
        if (order == null) {
            return out;
        }
        Store store = order.getStore();
        String storeName = store == null ? "" : trim(store.getName());
        String at = storeName.isEmpty() ? "" : " в «" + storeName + "»";
        String close = store == null ? "" : hhmm(store.getClosingHours());
        boolean courier = isCourier(order);
        String items = items(order);

        put(out, "📋 Нет боксов", items, box -> "Здравствуйте! К сожалению, " + box + at
                + " уже разобрали до вас 😔 Приносим извинения. Загляните в приложение FoodSave — новые боксы "
                + "появляются каждый день 💚");
        if (courier) {
            put(out, "📋 Курьер", items, box -> "Здравствуйте! Вы выбрали доставку курьером. Своих курьеров у нас нет 😔 "
                    + "Можем выставить онлайн-счёт, а курьера вы закажете в Яндексе. Вас такое устроит?");
        } else {
            put(out, "📋 Предоплата", items, box -> "Здравствуйте! Чтобы подтвердить бронь" + at
                    + ", нужна предоплата. Подскажите, пожалуйста, номер для счёта в Kaspi — после оплаты спокойно "
                    + "забирайте 💚");
            put(out, "📋 Не пришёл", items, box -> "Здравствуйте! Вы бронировали " + box + at
                    + (close.isEmpty() ? "" : " до " + close) + ", но не забрали 😔 Бокс откладывают специально для вас. "
                    + "Если планы меняются, предупредите, пожалуйста, заранее 💚");
        }
        put(out, "📋 Отзыв", items, box -> "Здравствуйте! Как вам " + box + at
                + "? Нам очень важно ваше мнение — поделитесь, пожалуйста, парой слов 🙏");
        return out;
    }

    private static void put(Map<String, String> out, String label, String items,
                            java.util.function.Function<String, String> text) {
        String full = text.apply(items.isEmpty() ? "бокс" : items);
        if (full.length() > COPY_LIMIT) {
            full = text.apply("бокс");
        }
        if (full.length() <= COPY_LIMIT) {
            out.put(label, full);
        }
    }

    /** https://t.me/+77071234567 for a Kazakhstan mobile number, otherwise null (no button). */
    static String chatUrl(String phone) {
        if (phone == null) {
            return null;
        }
        String digits = phone.replaceAll("\\D", "");
        if (digits.length() == 11 && digits.startsWith("8")) {
            digits = "7" + digits.substring(1);
        } else if (digits.length() == 10 && digits.startsWith("7")) {
            digits = "7" + digits;
        }
        if (digits.length() != 11 || !digits.startsWith("77")) {
            return null;
        }
        return "https://t.me/+" + digits;
    }

    /** 2GIS search for the brand, centred on the store; null when coordinates are missing or outside Astana. */
    static String twoGisUrl(Store store) {
        Double lat = store.getLatitude(), lon = store.getLongitude();
        if (lat == null || lon == null || lat < LAT_MIN || lat > LAT_MAX || lon < LON_MIN || lon > LON_MAX) {
            return null;
        }
        String brand = trim(store.getName()).split("\\|")[0].replaceAll("[\"«»]", " ").trim().replaceAll("\\s+", " ");
        String point = String.format(Locale.US, "%s%%2C%s%%2F17", strip(lon), strip(lat));
        if (brand.isEmpty()) {
            return "https://2gis.kz/astana/geo/" + String.format(Locale.US, "%s,%s", strip(lon), strip(lat));
        }
        return "https://2gis.kz/astana/search/" + URLEncoder.encode(brand, StandardCharsets.UTF_8).replace("+", "%20")
                + "?m=" + point;
    }

    private static String strip(double value) {
        return new java.math.BigDecimal(String.format(Locale.US, "%.6f", value)).stripTrailingZeros().toPlainString();
    }

    private static String items(Order order) {
        List<String> names = new ArrayList<>();
        if (order.getItems() != null) {
            for (OrderItem item : order.getItems()) {
                String n = item.getProduct() == null ? "" : trim(item.getProduct().getName());
                if (n.isEmpty()) {
                    continue;
                }
                int q = item.getQuantity() == null ? 1 : item.getQuantity();
                names.add(q > 1 ? "«" + n + "» × " + q : "«" + n + "»");
            }
        }
        return String.join(", ", names);
    }

    private static String firstName(User user) {
        return user == null ? "" : trim(user.getFirstName());
    }

    private static String trim(String value) {
        return value == null ? "" : value.trim();
    }
}
