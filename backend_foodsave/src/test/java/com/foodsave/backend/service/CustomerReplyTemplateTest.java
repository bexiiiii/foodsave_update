package com.foodsave.backend.service;

import com.foodsave.backend.domain.enums.DeliveryType;
import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.OrderItem;
import com.foodsave.backend.entity.Product;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.User;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CustomerReplyTemplateTest {

    @Test
    void fullPickupReply() {
        String text = CustomerReplyTemplate.build(order(store(51.100875, 71.417329, "87064079572"), "Айгерим", 2));
        assertEquals("""
                Здравствуйте, Айгерим!
                Вы забронировали «Клубника в шоколаде» × 2 в «Pate | Бухар жырау» 💚

                Адрес: Бухар жырау, 28Б
                2ГИС: https://2gis.kz/astana/search/Pate?m=71.417329%2C51.100875%2F17
                Забрать до: 22:00

                Номер для связи с продавцом: 87064079572. Пожалуйста, позвоните, когда будете подходить, \
                и скажите, что вы от FoodSave 💚""", text);
    }

    @Test
    void missingDataIsLeftOutNotGuessed() {
        Store store = store(null, null, null);
        store.setClosingHours(null);
        String text = CustomerReplyTemplate.build(order(store, null, 1));
        assertTrue(text.startsWith("Здравствуйте!\nВы забронировали «Клубника в шоколаде» в «Pate | Бухар жырау»"));
        assertFalse(text.contains("2ГИС"));
        assertFalse(text.contains("Забрать до"));
        assertFalse(text.contains("Номер для связи"));
    }

    @Test
    void howToFindGoesRightAfterAddress() {
        Store store = store(null, null, null);
        store.setPickupInstructions("  5 подъезд, домофон #4230  ");
        String text = CustomerReplyTemplate.build(order(store, null, 1));
        assertTrue(text.contains("Адрес: Бухар жырау, 28Б\nКак найти: 5 подъезд, домофон #4230\n"));
    }

    @Test
    void automaticPickupBlockIsEscapedHtml() {
        Store store = store(51.100875, 71.417329, "8 700 000 00 00");
        store.setName("KULINAR&CA | Нурлы жол");
        store.setPickupInstructions("вход <справа>");
        String block = CustomerReplyTemplate.pickupBlockHtml(order(store, null, 1), true, true);
        assertTrue(block.startsWith("\n\n<b>Как забрать</b>\nАдрес: Бухар жырау, 28Б\nКак найти: вход &lt;справа&gt;\n"));
        assertTrue(block.contains("<a href=\"https://2gis.kz/astana/search/KULINAR%26CA?m=71.417329%2C51.100875%2F17\">"));
        assertTrue(block.contains("Забрать до: 22:00"));
        assertTrue(block.contains("Номер продавца: 8 700 000 00 00."));
        String short_ = CustomerReplyTemplate.pickupBlockHtml(order(store, null, 1), false, false);
        assertFalse(short_.contains("Адрес:"));
        assertFalse(short_.contains("Забрать до"));
    }

    @Test
    void noPickupBlockForCourierOrWhenNothingToAdd() {
        Order courier = order(store(51.1, 71.4, "1"), null, 1);
        courier.setDeliveryType(DeliveryType.COURIER);
        assertNull(CustomerReplyTemplate.pickupBlockHtml(courier, true, true));
        assertNull(CustomerReplyTemplate.pickupBlockHtml(order(store(null, null, null), null, 1), false, false));
    }

    @Test
    void appOrderWithoutTypeButOtherAddressIsCourier() {
        Order order = order(store(51.1, 71.4, "1"), null, 1);
        order.setDeliveryType(null);
        order.setDeliveryAddress("Кабанбай батыра 11, кв 5");
        assertTrue(CustomerReplyTemplate.isCourier(order));
        assertNull(CustomerReplyTemplate.build(order));
        assertNull(CustomerReplyTemplate.pickupBlockHtml(order, true, true));
        order.setDeliveryAddress("Бухар жырау, 28Б");
        assertFalse(CustomerReplyTemplate.isCourier(order));
        order.setDeliveryAddress(null);
        assertFalse(CustomerReplyTemplate.isCourier(order));
    }

    @Test
    void secondsAreTrimmedFromHours() {
        assertEquals("18:00", CustomerReplyTemplate.hhmm("18:00:00"));
        assertEquals("до закрытия", CustomerReplyTemplate.hhmm(" до закрытия "));
        Store store = store(null, null, null);
        store.setClosingHours("21:00:00");
        String t = CustomerReplyTemplate.build(order(store, null, 1));
        assertTrue(t.contains("Забрать до: 21:00") && !t.contains("21:00:00"), t);
    }

    @Test
    void coordinatesOutsideAstanaGiveNoLink() {
        assertNull(CustomerReplyTemplate.twoGisUrl(store(51.16, 72.43, null)));
    }

    @Test
    void courierOrdersGetNoPickupReply() {
        Order order = order(store(51.1, 71.4, null), null, 1);
        order.setDeliveryType(DeliveryType.COURIER);
        assertNull(CustomerReplyTemplate.build(order));
    }

    @Test
    void chatUrlNormalisesKazakhPhones() {
        assertEquals("https://t.me/+77074403678", CustomerReplyTemplate.chatUrl("+7 707 440 36 78"));
        assertEquals("https://t.me/+77074403678", CustomerReplyTemplate.chatUrl("87074403678"));
        assertEquals("https://t.me/+77074403678", CustomerReplyTemplate.chatUrl("7074403678"));
        assertNull(CustomerReplyTemplate.chatUrl("12345"));
        assertNull(CustomerReplyTemplate.chatUrl(null));
        assertNull(CustomerReplyTemplate.chatUrl("+7 495 123 45 67"));   // not a Kazakhstan mobile
    }

    @Test
    void quickRepliesUseOrderFactsAndFitTelegramCopyLimit() {
        java.util.Map<String, String> r = CustomerReplyTemplate.quickReplies(order(store(51.1, 71.4, null), null, 1));
        assertEquals(java.util.List.of("📋 Нет боксов", "📋 Предоплата", "📋 Не пришёл", "📋 Отзыв"),
                java.util.List.copyOf(r.keySet()));
        assertTrue(r.get("📋 Не пришёл").contains("«Клубника в шоколаде» в «Pate | Бухар жырау» до 22:00"));
        r.values().forEach(t -> assertTrue(t.length() <= CustomerReplyTemplate.COPY_LIMIT, t));
    }

    @Test
    void longBoxListFallsBackToWordBox() {
        Order order = order(store(51.1, 71.4, null), null, 1);
        for (int i = 0; i < 12; i++) {
            Product p = new Product();
            p.setName("Очень длинное название бокса номер " + i);
            OrderItem item = new OrderItem();
            item.setProduct(p);
            item.setQuantity(1);
            order.getItems().add(item);
        }
        java.util.Map<String, String> r = CustomerReplyTemplate.quickReplies(order);
        assertTrue(r.get("📋 Отзыв").startsWith("Здравствуйте! Как вам бокс в «Pate"));
        r.values().forEach(t -> assertTrue(t.length() <= CustomerReplyTemplate.COPY_LIMIT, t));
    }

    private static Store store(Double lat, Double lon, String phone) {
        Store store = new Store();
        store.setName("Pate | Бухар жырау");
        store.setAddress("Бухар жырау, 28Б");
        store.setClosingHours("22:00");
        store.setLatitude(lat);
        store.setLongitude(lon);
        store.setPhone(phone);
        return store;
    }

    private static Order order(Store store, String firstName, int quantity) {
        Product product = new Product();
        product.setName("Клубника в шоколаде");
        OrderItem item = new OrderItem();
        item.setProduct(product);
        item.setQuantity(quantity);
        Order order = new Order();
        order.setStore(store);
        order.setDeliveryType(DeliveryType.PICKUP);
        order.getItems().add(item);
        if (firstName != null) {
            User user = new User();
            user.setFirstName(firstName);
            order.setUser(user);
        }
        return order;
    }
}
