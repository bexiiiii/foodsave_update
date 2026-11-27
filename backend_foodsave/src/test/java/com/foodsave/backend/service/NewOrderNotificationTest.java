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
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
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

        ArgumentCaptor<TelegramBotService.TelegramMessagePayload> sent =
                ArgumentCaptor.forClass(TelegramBotService.TelegramMessagePayload.class);
        verify(bot).sendManagerMessage(eq(100L), sent.capture());
        TelegramBotService.TelegramMessagePayload p = sent.getValue();
        assertTrue(p.text().startsWith("<b>🆕 Новая бронь #TEST-1</b>"));
        assertTrue(p.text().contains("<b>Готовый ответ клиенту</b>"));
        assertTrue(p.text().contains("<pre>Здравствуйте, Айгерим!"));
        assertTrue(p.text().endsWith("</pre>"));
        assertEquals("💬 Написать клиенту", p.buttonText());
        assertEquals("https://t.me/+77074403678", p.buttonUrl());
        assertTrue(p.text().length() < 4096);

        String out = System.getProperty("sampleOut");
        if (out != null) {          // used to send a visual sample to Telegram by hand
            Files.writeString(Path.of(out), p.text() + "\n\u0000" + p.buttonText() + "\n\u0000" + p.buttonUrl());
        }
    }

    @Test
    void courierBookingStaysAsBefore() {
        ReflectionTestUtils.setField(service, "recipientChatIds", "100");
        Order order = sampleOrder(DeliveryType.COURIER, "not a phone");
        when(orders.markOrderNotificationPending(anyLong())).thenReturn(1);
        when(orders.findById(anyLong())).thenReturn(Optional.of(order));

        service.notifyNewOrder(order);

        ArgumentCaptor<TelegramBotService.TelegramMessagePayload> sent =
                ArgumentCaptor.forClass(TelegramBotService.TelegramMessagePayload.class);
        verify(bot).sendManagerMessage(eq(100L), sent.capture());
        assertTrue(!sent.getValue().text().contains("Готовый ответ"));
        assertNull(sent.getValue().buttonUrl());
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
