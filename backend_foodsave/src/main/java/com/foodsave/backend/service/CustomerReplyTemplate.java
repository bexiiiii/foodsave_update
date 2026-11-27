package com.foodsave.backend.service;

import com.foodsave.backend.domain.enums.DeliveryType;
import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.OrderItem;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.User;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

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
        if (store == null || order.getDeliveryType() == DeliveryType.COURIER) {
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
        String gis = twoGisUrl(store);
        if (gis != null) {
            lines.add("2ГИС: " + gis);
        }
        if (!trim(store.getClosingHours()).isEmpty()) {
            lines.add("Забрать до: " + trim(store.getClosingHours()));
        }
        String phone = trim(store.getPhone());
        if (!phone.isEmpty()) {
            lines.add("");
            lines.add("Номер для связи с продавцом: " + phone + ". Пожалуйста, позвоните, когда будете "
                    + "подходить, и скажите, что вы от FoodSave 💚");
        }
        return String.join("\n", lines).trim();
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
