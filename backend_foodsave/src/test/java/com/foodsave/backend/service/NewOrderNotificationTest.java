package com.foodsave.backend.service;

import com.foodsave.backend.domain.enums.DeliveryType;
import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.OrderItem;
import com.foodsave.backend.entity.Product;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.User;
import com.foodsave.backend.repository.NotificationSettingsRepository;
import com.foodsave.backend.repository.OrderRepository;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.test.util.ReflectionTestUtils;

import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/** The whole "Новая бронь" message as managers receive it: ready reply block plus the chat button. */
class NewOrderNotificationTest {

    private final TelegramBotService bot = mock(TelegramBotService.class);
    private final OrderRepository orders = mock(OrderRepository.class);
    private final TelegramOrderNotificationService service =
            new TelegramOrderNotificationService(bot, orders, mock(NotificationSettingsRepository.class));

    @Test
    void pickupBookingCarriesReadyReplyAndChatButton() throws Exception {
        ReflectionTestUtils.setField(service, "recipientChatIds", "100");
        Order order = sampleOrder(DeliveryType.PICKUP, "+7 707 440 36 78");
        when(orders.markOrderNotificationPending(anyLong())).thenReturn(1);
        when(orders.findById(anyLong())).thenReturn(Optional.of(order));

        service.notifyNewOrder(order);

        ArgumentCaptor<String> text = ArgumentCaptor.forClass(String.class);
        @SuppressWarnings("unchecked")
        ArgumentCaptor<List<List<Map<String, Object>>>> keys = ArgumentCaptor.forClass(List.class);
        verify(bot).sendManagerMessageWithKeyboard(eq(100L), text.capture(), keys.capture());
        String t = text.getValue();
        assertTrue(t.startsWith("<b>🆕 Новая бронь #TEST-1</b>"));
        assertTrue(t.contains("<pre>Здравствуйте, Айгерим!"));
        assertTrue(t.endsWith("</pre>"));
        assertTrue(t.length() < 4096);
        List<List<Map<String, Object>>> rows = keys.getValue();
        assertEquals(Map.of("text", "💬 Написать клиенту", "url", "https://t.me/+77074403678"), rows.get(0).get(0));
        List<String> labels = rows.stream().skip(1).flatMap(List::stream).map(b -> (String) b.get("text")).toList();
        assertEquals(List.of("📋 Нет боксов", "📋 Предоплата", "📋 Не пришёл", "📋 Отзыв"), labels);
        for (List<Map<String, Object>> row : rows.subList(1, rows.size())) {
            assertTrue(row.size() <= 2);
            for (Map<String, Object> b : row) {
                String copied = (String) ((Map<?, ?>) b.get("copy_text")).get("text");
                assertTrue(copied.length() <= 256, copied);
            }
        }

        String out = System.getProperty("sampleOut");
        if (out != null) {          // used to send a visual sample to Telegram by hand
            Files.writeString(Path.of(out), t + "\n\u0000" + new com.fasterxml.jackson.databind.ObjectMapper()
                    .writeValueAsString(rows));
        }
    }

    @Test
    void courierBookingStaysAsBefore() {
        ReflectionTestUtils.setField(service, "recipientChatIds", "100");
        Order order = sampleOrder(DeliveryType.COURIER, "not a phone");
        when(orders.markOrderNotificationPending(anyLong())).thenReturn(1);
        when(orders.findById(anyLong())).thenReturn(Optional.of(order));

        service.notifyNewOrder(order);

        ArgumentCaptor<String> text = ArgumentCaptor.forClass(String.class);
        @SuppressWarnings("unchecked")
        ArgumentCaptor<List<List<Map<String, Object>>>> keys = ArgumentCaptor.forClass(List.class);
        verify(bot).sendManagerMessageWithKeyboard(eq(100L), text.capture(), keys.capture());
        assertTrue(!text.getValue().contains("Готовый ответ"));
        List<String> labels = keys.getValue().stream().flatMap(List::stream).map(b -> (String) b.get("text")).toList();
        assertEquals(List.of("📋 Нет боксов", "📋 Курьер", "📋 Отзыв"), labels);    // no chat button: bad phone
    }

    static Order sampleOrder(DeliveryType type, String phone) {
        Store store = new Store();
        store.setName("Pate | Бухар жырау");
        store.setAddress("Бухар жырау улица, 28Б");
        store.setClosingHours("22:00");
        store.setLatitude(51.100875);
        store.setLongitude(71.417329);
        store.setPhone("8 700 000 00 00");
        Product product = new Product();
        product.setName("Синнабон ореховый");
        OrderItem item = new OrderItem();
        item.setProduct(product);
        item.setQuantity(1);
        item.setUnitPrice(new BigDecimal("960"));
        item.setTotalPrice(new BigDecimal("960"));
        User user = new User();
        user.setFirstName("Айгерим");
        Order order = new Order();
        order.setId(1L);
        order.setOrderNumber("TEST-1");
        order.setStore(store);
        order.setUser(user);
        order.setDeliveryType(type);
        order.setContactPhone(phone);
        order.setTotal(new BigDecimal("960"));
        order.setCreatedAt(LocalDateTime.of(2026, 11, 28, 18, 5));
        order.getItems().add(item);
        return order;
    }
}
