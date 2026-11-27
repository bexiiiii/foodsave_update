package com.foodsave.backend.service;

import com.foodsave.backend.domain.enums.DeliveryType;
import com.foodsave.backend.domain.enums.OrderStatus;
import com.foodsave.backend.domain.enums.PaymentMethod;
import com.foodsave.backend.domain.enums.PaymentStatus;
import com.foodsave.backend.domain.enums.ProductEventSource;
import com.foodsave.backend.domain.enums.ProductEventType;
import com.foodsave.backend.domain.enums.ReservationActorType;
import com.foodsave.backend.dto.analytics.ProductEventRequest;
import com.foodsave.backend.dto.OrderDTO;
import com.foodsave.backend.dto.miniapp.MiniAppReservationRequest;
import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.OrderItem;
import com.foodsave.backend.entity.Product;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.User;
import com.foodsave.backend.exception.InsufficientStockException;
import com.foodsave.backend.exception.ResourceNotFoundException;
import com.foodsave.backend.repository.OrderRepository;
import com.foodsave.backend.repository.UserRepository;
import com.foodsave.backend.security.SecurityUtils;
import org.springframework.cache.annotation.CacheEvict;
import org.springframework.cache.annotation.Caching;
import org.springframework.transaction.annotation.Transactional;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.concurrent.ThreadLocalRandom;
import jakarta.persistence.EntityNotFoundException;

@Service
@RequiredArgsConstructor
@Slf4j
public class MiniAppReservationService {

    private static final DateTimeFormatter RESERVATION_TIME_FORMAT = DateTimeFormatter.ofPattern("d MMMM HH:mm", new Locale("ru"));
    private static final ZoneId DEFAULT_TIME_ZONE = ZoneId.of("Asia/Almaty");

    private final OrderRepository orderRepository;
    private final ProductService productService;
    private final SecurityUtils securityUtils;
    private final TelegramBotService telegramBotService;
    private final TelegramOrderNotificationService telegramOrderNotificationService;
    private final UserRepository userRepository;
    private final ProductEventService productEventService;
    private final ReservationStatusService reservationStatusService;

    @Value("${telegram.order-notifications.notify-store-users:false}")
    private boolean notifyStoreUsersDirectly;

    @Transactional
    @Caching(evict = {
            @CacheEvict(value = "userOrders", allEntries = true),
            @CacheEvict(value = "storeOrders", allEntries = true)
    })
    public OrderDTO createReservation(MiniAppReservationRequest request) {
        log.info("=== RESERVATION START === request={}", request);
        
        int quantity = request == null ? 1 : Math.max(1, request.normalizedQuantity());
        Long productId = request != null ? request.productId() : null;

        log.info("Parsed request: productId={}, quantity={}", productId, quantity);

        if (productId == null) {
            log.error("Product ID is null");
            throw new IllegalArgumentException("Product id is required for reservation");
        }

        User user = securityUtils.getCurrentUser();
        if (user == null) {
            log.error("getCurrentUser() returned null");
            throw new IllegalStateException("Не удалось определить пользователя. Откройте мини-приложение через Telegram и повторите попытку.");
        }

        log.info("User authenticated: userId={}, telegramId={}", 
            user.getId(), user.getTelegramUserId());

        productEventService.trackAsync(new ProductEventRequest(
                ProductEventType.RESERVATION_STARTED,
                null,
                user.getTelegramUserId(),
                null,
                null,
                null,
                productId,
                null,
                null,
                resolveSource(request),
                null,
                request != null ? request.campaignId() : null,
                request != null ? request.telegramPostId() : null,
                request != null ? request.notificationId() : null,
                request != null ? request.notificationGroupId() : null,
                null,
                request != null ? request.startParam() : null,
                request != null ? request.sessionId() : null,
                "miniapp",
                null,
                null,
                null,
                user.getTelegramLanguageCode(),
                buildReservationEventKey("started", user.getId(), productId, request),
                java.util.Map.of("quantity", quantity)
        ));

        if (user.getTelegramUserId() == null) {
            log.warn("Mini-app reservation requested by user {} without linked telegram id", user.getId());
            throw new IllegalStateException("Не удалось найти ваш Telegram профиль. Откройте FoodSave Mini App из бота и попробуйте снова.");
        }

        Product product;
        try {
            log.info("Reserving product stock...");
            product = productService.reserveProductStock(productId, quantity);
            log.info("Product reserved: id={}, name={}, price={}", 
                product.getId(), product.getName(), product.getPrice());
        } catch (EntityNotFoundException ex) {
            log.error("Product not found: {}", productId);
            throw new ResourceNotFoundException("Product not found with id: " + productId);
        } catch (InsufficientStockException ex) {
            log.warn("Insufficient stock for product {} (requested={})", productId, quantity);
            throw new IllegalArgumentException("Недостаточно коробок на складе. Попробуйте уменьшить количество или выбрать другой продукт.");
        }

        log.info("Creating order...");
        Order order = new Order();
        order.setUser(user);
        order.setStore(product.getStore());
        order.setOrderNumber(generateUniqueOrderNumber());
        order.setStatus(OrderStatus.CREATED);
        order.setPaymentStatus(PaymentStatus.PENDING);
        order.setPaymentMethod(PaymentMethod.CASH);
        order.setAcquisitionSource(request != null ? request.acquisitionSource() : null);
        order.setCampaignId(request != null ? request.campaignId() : null);
        order.setNotificationId(request != null ? request.notificationId() : null);
        order.setNotificationGroupId(request != null ? request.notificationGroupId() : null);
        order.setTelegramPostId(request != null ? request.telegramPostId() : null);
        order.setStartParam(request != null ? request.startParam() : null);
        order.setStatusActorType(ReservationActorType.USER);
        DeliveryType deliveryType = request.deliveryType() != null ? request.deliveryType() : DeliveryType.PICKUP;
        order.setDeliveryType(deliveryType);

        String phone = (request.contactPhone() != null && !request.contactPhone().isBlank())
                ? request.contactPhone().trim()
                : resolvePhone(user);
        order.setContactPhone(phone);

        order.setDeliveryAddress(product.getStore() != null ? product.getStore().getAddress() : null);
        order.setDeliveryNotes(request.note() != null && !request.note().isBlank()
                ? request.note().trim()
                : (deliveryType == DeliveryType.COURIER
                        ? "Доставка курьером через мини-приложение"
                        : "Telegram бронирование через мини-приложение"));

        OrderItem item = new OrderItem();
        item.setOrder(order);
        item.setProduct(product);
        item.setQuantity(quantity);

        BigDecimal unitPrice = product.getPrice() != null ? product.getPrice() : BigDecimal.ZERO;
        item.setUnitPrice(unitPrice);
        item.calculateTotalPrice();

        order.addItem(item);
        order.calculateTotals();

        log.info("Saving order: orderNumber={}", order.getOrderNumber());
        Order savedOrder = orderRepository.save(order);
        reservationStatusService.recordInitialStatus(savedOrder, ReservationActorType.USER);
        log.info("Order saved: orderId={}, orderNumber={}", 
            savedOrder.getId(), savedOrder.getOrderNumber());

        // Validate response mapping before sending notifications to customers or partners.
        OrderDTO response = OrderDTO.fromEntity(savedOrder);

        productEventService.trackAsync(new ProductEventRequest(
                ProductEventType.RESERVATION_CREATED,
                null,
                user.getTelegramUserId(),
                savedOrder.getId(),
                product.getStore() != null ? product.getStore().getId() : null,
                product.getStore() != null ? product.getStore().getId() : null,
                product.getId(),
                null,
                null,
                resolveSource(request),
                null,
                request != null ? request.campaignId() : null,
                request != null ? request.telegramPostId() : null,
                request != null ? request.notificationId() : null,
                request != null ? request.notificationGroupId() : null,
                null,
                request != null ? request.startParam() : null,
                request != null ? request.sessionId() : null,
                "miniapp",
                null,
                null,
                null,
                user.getTelegramLanguageCode(),
                buildReservationEventKey("created", user.getId(), productId, request),
                java.util.Map.of(
                        "quantity", quantity,
                        "reservationStatus", savedOrder.getStatus().name(),
                        "boxPrice", unitPrice
                )
        ));
        
        log.info("Mini-app reservation order {} created for user {} (product {} store {})",
                savedOrder.getOrderNumber(), user.getId(), product.getId(),
                product.getStore() != null ? product.getStore().getId() : null);

        log.info("Sending Telegram confirmation...");
        Boolean customerNotified = user.getTelegramUserId() == null ? null : Boolean.FALSE;
        try {
            if (customerNotified != null) {
                customerNotified = sendTelegramConfirmation(user, savedOrder, product);
            }
            log.info("Telegram confirmation sent: {}", customerNotified);
        } catch (Exception e) {
            log.error("Failed to send Telegram confirmation", e);
        }

        if (notifyStoreUsersDirectly) {
            try {
                sendSellerNotification(user, savedOrder, product);
            } catch (Exception e) {
                log.error("Failed to send seller notification for order {}", savedOrder.getOrderNumber(), e);
            }
        }

        try {
            telegramOrderNotificationService.notifyNewOrder(savedOrder, customerNotified);
        } catch (Exception e) {
            log.error("Failed to send configured Telegram order notification for order {}",
                    savedOrder.getOrderNumber(), e);
        }

        log.info("=== RESERVATION COMPLETE === orderId={}", savedOrder.getId());
        return response;
    }

    private void sendSellerNotification(User customer, Order order, Product product) {
        Store store = product.getStore();
        if (store == null) return;

        java.util.Set<Long> sellerChatIds = new java.util.HashSet<>();
        if (store.getOwner() != null && store.getOwner().getTelegramUserId() != null) {
            sellerChatIds.add(store.getOwner().getTelegramUserId());
        }
        try {
            for (User u : userRepository.findByStoreId(store.getId())) {
                if (u.getTelegramUserId() != null) {
                    sellerChatIds.add(u.getTelegramUserId());
                }
            }
        } catch (Exception e) {
            log.warn("Failed to load store users for notification, storeId={}", store.getId(), e);
        }
        if (sellerChatIds.isEmpty()) return;

        OrderItem item = order.getItems().isEmpty() ? null : order.getItems().get(0);
        int quantity = item != null && item.getQuantity() != null ? item.getQuantity() : 1;
        String customerName = java.util.stream.Stream.of(customer.getFirstName(), customer.getLastName())
                .filter(s -> s != null && !s.isBlank())
                .reduce((a, b) -> a + " " + b)
                .orElse(customer.getTelegramUsername() != null ? "@" + customer.getTelegramUsername() : "—");
        String phone = order.getContactPhone() != null ? order.getContactPhone() : "—";

        StringBuilder text = new StringBuilder();
        text.append("<b>🆕 Новый заказ #").append(html(order.getOrderNumber())).append("</b>\n");
        text.append(html(orUnknown(store.getName()))).append("\n\n");
        text.append("• ").append(html(orUnknown(product.getName()))).append(" × ").append(quantity).append("\n");
        text.append("\nИтого: ").append(formatPrice(order.getTotal())).append("\n");
        text.append("Клиент: ").append(html(customerName)).append("\n");
        text.append("Телефон: ").append(html(phone));
        appendBlacklistWarning(text, customer);

        for (Long chatId : sellerChatIds) {
            try {
                telegramBotService.sendMessage(chatId, new TelegramBotService.TelegramMessagePayload(
                        text.toString(), null, null, null
                ));
            } catch (Exception e) {
                log.warn("Failed to notify seller {} about order {}", chatId, order.getOrderNumber(), e);
            }
        }
        log.info("Order {} seller notification sent to {} chat(s)", order.getOrderNumber(), sellerChatIds.size());
    }

    private void appendBlacklistWarning(StringBuilder text, User customer) {
        if (customer == null || !customer.isBlacklisted()) {
            return;
        }

        text.append("\n\n<b>⚠️ Внимание! Клиент в черном списке.</b>");
        if (customer.getBlacklistReason() != null && !customer.getBlacklistReason().isBlank()) {
            text.append("\nПричина: ").append(html(customer.getBlacklistReason().trim()));
        }
    }

    private boolean sendTelegramConfirmation(User user, Order order, Product product) {
        Long chatId = user.getTelegramUserId();
        if (chatId == null) {
            log.warn("Skipping Telegram confirmation for order {} because chat id is missing", order.getId());
            return false;
        }

        String message = buildConfirmationMessage(user, order, product);
        return telegramBotService.sendMessage(chatId, new TelegramBotService.TelegramMessagePayload(
                message,
                null,
                null,
                null
        ));
    }

    private String buildConfirmationMessage(User user, Order order, Product product) {
        Store store = product.getStore();
        OrderItem item = order.getItems().isEmpty() ? null : order.getItems().get(0);
        int quantity = item != null && item.getQuantity() != null ? item.getQuantity() : 1;

        String formattedTotal = formatPrice(item != null ? item.getTotalPrice() : order.getTotal());
        String formattedUnit = formatPrice(item != null ? item.getUnitPrice() : product.getPrice());

        StringBuilder messageBuilder = new StringBuilder();
        messageBuilder.append("Заказ №").append(order.getOrderNumber()).append("\n");
        messageBuilder.append("Бокс: ").append(html(orUnknown(product.getName()))).append("\n");
        messageBuilder.append("Магазин: ").append(store != null ? html(orUnknown(store.getName())) : "не указано").append("\n");
        if (store != null && store.getAddress() != null && !store.getAddress().isBlank()) {
            messageBuilder.append("Адрес: ").append(html(store.getAddress())).append("\n");
        }
        messageBuilder.append("Количество: ").append(quantity).append(" шт.\n");
        messageBuilder.append("Цена за шт.: ").append(formattedUnit).append("\n");
        messageBuilder.append("Сумма: ").append(formattedTotal).append("\n");
        String deliveryLabel = order.getDeliveryType() == DeliveryType.COURIER
                ? "Доставка курьером"
                : "Самовывоз";
        messageBuilder.append("Тип доставки: ").append(deliveryLabel).append("\n");
        if (order.getContactPhone() != null) {
            messageBuilder.append("Контактный телефон: ").append(html(order.getContactPhone())).append("\n");
        }
       

        if (store != null && store.getClosingHours() != null && !store.getClosingHours().isBlank()) {
            messageBuilder.append("Заберите бокс до: ").append(html(store.getClosingHours())).append("\n");
        }
        String pickup = CustomerReplyTemplate.pickupBlockHtml(order, false, false);
        if (pickup != null) {
            messageBuilder.append(pickup.substring(1)).append("\n\n");
        }

        String formattedTime = RESERVATION_TIME_FORMAT.format(LocalDateTime.now(DEFAULT_TIME_ZONE));
        messageBuilder.append("Время бронирования: ").append(formattedTime);

        String reserverName = user.getFirstName() != null ? html(user.getFirstName()) : "вас";
        messageBuilder.append("\n\nЗаказ закреплён за ").append(reserverName)
                .append(".  Если появятся вопросы — используйте команду /help.");

        return messageBuilder.toString();
    }

    private String formatPrice(BigDecimal value) {
        BigDecimal target = value != null ? value : BigDecimal.ZERO;
        String formatted = String.format(Locale.US, "%,.0f ₸", target.doubleValue());
        return formatted.replace(',', ' ');
    }

    private String orUnknown(String value) {
        if (value == null || value.isBlank()) {
            return "не указано";
        }
        return value;
    }

    private String html(String value) {
        if (value == null) {
            return "";
        }
        return value
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;");
    }

    private String resolvePhone(User user) {
        if (user.getPhone() != null && !user.getPhone().isBlank()) {
            return user.getPhone();
        }
        return "+7 000 000 0000";
    }

    private String generateUniqueOrderNumber() {
        String orderNumber;
        do {
            orderNumber = generateOrderNumber();
        } while (orderRepository.existsByOrderNumber(orderNumber));
        return orderNumber;
    }

    private String generateOrderNumber() {
        int random = ThreadLocalRandom.current().nextInt(0, 1_000_000);
        return String.format("%06d", random);
    }

    private ProductEventSource resolveSource(MiniAppReservationRequest request) {
        if (request == null || request.acquisitionSource() == null || request.acquisitionSource().isBlank()) {
            return ProductEventSource.direct;
        }
        try {
            return ProductEventSource.valueOf(request.acquisitionSource());
        } catch (IllegalArgumentException ignored) {
            return ProductEventSource.unknown;
        }
    }

    private String buildReservationEventKey(String phase, Long userId, Long productId, MiniAppReservationRequest request) {
        String session = request != null && request.sessionId() != null ? request.sessionId() : "nosession";
        return "reservation-" + phase + "-" + userId + "-" + productId + "-" + session;
    }
}
