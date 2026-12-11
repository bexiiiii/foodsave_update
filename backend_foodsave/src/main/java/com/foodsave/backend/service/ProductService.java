package com.foodsave.backend.service;

import com.foodsave.backend.entity.Product;
import com.foodsave.backend.entity.ProductGalleryImage;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.entity.Category;
import com.foodsave.backend.dto.ProductGalleryImageDTO;
import com.foodsave.backend.dto.ProductDTO;
import com.foodsave.backend.dto.ProductStatsDTO;
import com.foodsave.backend.exception.InsufficientStockException;
import com.foodsave.backend.exception.ApiException;
import org.springframework.http.HttpStatus;
import com.foodsave.backend.repository.ProductRepository;
import com.foodsave.backend.repository.StoreRepository;
import com.foodsave.backend.repository.CategoryRepository;
import com.foodsave.backend.repository.NotificationSettingsRepository;
import com.foodsave.backend.repository.FavoriteRepository;
import com.foodsave.backend.repository.ProductEventRepository;
import com.foodsave.backend.domain.enums.ProductEventType;
import com.foodsave.backend.domain.enums.ProductAvailabilityState;
import com.foodsave.backend.domain.enums.ProductStatus;
import com.foodsave.backend.util.SecurityUtil;
import com.foodsave.backend.security.AuthorizationService;
import com.foodsave.backend.util.ProductAvailability;
import jakarta.persistence.EntityNotFoundException;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.cache.annotation.CacheEvict;
import org.springframework.cache.annotation.Cacheable;
import org.springframework.cache.annotation.Caching;
import org.springframework.core.task.TaskExecutor;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import java.util.Optional;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;
import java.util.Map;
import java.util.HashMap;
import java.util.Comparator;
import java.util.stream.Collectors;

@Service
@Transactional
@Slf4j
public class ProductService {

    private final ProductRepository productRepository;
    private final StoreRepository storeRepository;
    private final CategoryRepository categoryRepository;
    private final SecurityUtil securityUtil;
    private final com.foodsave.backend.repository.UserRepository userRepository;
    private final TelegramBotService telegramBotService;
    private final TaskExecutor telegramNotificationExecutor;
    private final NotificationSettingsRepository notificationSettingsRepository;
    private final RealtimeEventService realtimeEventService;
    private final NotificationGroupService notificationGroupService;
    private final AuthorizationService authorizationService;
    private final ProductAvailabilityService productAvailabilityService;
    private final FavoriteRepository favoriteRepository;
    private final ProductEventRepository productEventRepository;

    public ProductService(ProductRepository productRepository,
                          StoreRepository storeRepository,
                          CategoryRepository categoryRepository,
                          SecurityUtil securityUtil,
                          com.foodsave.backend.repository.UserRepository userRepository,
                          TelegramBotService telegramBotService,
                          @Qualifier("telegramNotificationExecutor") TaskExecutor telegramNotificationExecutor,
                          NotificationSettingsRepository notificationSettingsRepository,
                          RealtimeEventService realtimeEventService,
                          NotificationGroupService notificationGroupService,
                          AuthorizationService authorizationService,
                          ProductAvailabilityService productAvailabilityService,
                          FavoriteRepository favoriteRepository,
                          ProductEventRepository productEventRepository) {
        this.productRepository = productRepository;
        this.storeRepository = storeRepository;
        this.categoryRepository = categoryRepository;
        this.securityUtil = securityUtil;
        this.userRepository = userRepository;
        this.telegramBotService = telegramBotService;
        this.telegramNotificationExecutor = telegramNotificationExecutor;
        this.notificationSettingsRepository = notificationSettingsRepository;
        this.realtimeEventService = realtimeEventService;
        this.notificationGroupService = notificationGroupService;
        this.authorizationService = authorizationService;
        this.productAvailabilityService = productAvailabilityService;
        this.favoriteRepository = favoriteRepository;
        this.productEventRepository = productEventRepository;
    }

    public Page<ProductDTO> getAllProducts(Pageable pageable) {
        log.info("DEBUG: Getting all products");
        log.info("DEBUG: Current user admin check: {}", securityUtil.isCurrentUserAdmin());
        
        if (securityUtil.isCurrentUserAdmin()) {
            // Super admins see all products
            log.info("DEBUG: User is admin, fetching all products");
            Page<Product> products = productRepository.findAllWithStoreAndCategory(pageable);
            log.info("DEBUG: Found {} products in database", products.getTotalElements());
            return products.map(this::convertToDTO);
        } else {
            // Check if user is a store manager
            org.springframework.security.core.Authentication authentication = 
                org.springframework.security.core.context.SecurityContextHolder.getContext().getAuthentication();
            
            if (authentication != null && authentication.getPrincipal() instanceof com.foodsave.backend.security.UserPrincipal) {
                com.foodsave.backend.security.UserPrincipal userPrincipal = 
                    (com.foodsave.backend.security.UserPrincipal) authentication.getPrincipal();
                
                if (userPrincipal.getRole() == com.foodsave.backend.domain.enums.UserRole.STORE_MANAGER) {
                    // Manager sees only products from their managed store
                    log.info("DEBUG: User is store manager, fetching managed store products");
                    Long managedStoreId = getCurrentManagedStoreId(userPrincipal.getId());
                    if (managedStoreId != null) {
                        Page<Product> products = productRepository.findByStoreId(managedStoreId, pageable);
                        log.info("DEBUG: Found {} products for managed store {}", products.getTotalElements(), managedStoreId);
                        return products.map(this::convertToDTO);
                    }
                }
            }
            
            // Store users see only their store's products
            log.info("DEBUG: User is store owner, fetching store products");
            Set<Long> userStoreIds = getAccessibleStoreIds();
            log.info("DEBUG: User store IDs: {}", userStoreIds);
            if (userStoreIds.isEmpty()) {
                return Page.empty(pageable);
            }
            return productRepository.findByStoreIdIn(userStoreIds, pageable)
                    .map(this::convertToDTO);
        }
    }

    @Transactional(readOnly = true)
    public ProductStatsDTO getProductStats() {
        if (securityUtil.isCurrentUserAdmin()) {
            return toProductStats(productRepository.getProductStats());
        }

        Set<Long> storeIds = getAccessibleStoreIds();
        if (storeIds.isEmpty()) {
            return new ProductStatsDTO(0, 0, 0, 0, BigDecimal.ZERO, 0.0);
        }
        return toProductStats(productRepository.getProductStatsByStoreIdIn(storeIds));
    }

    private ProductStatsDTO toProductStats(Object[] values) {
        return ProductStatsMapping.fromAggregate(values);
    }

    private Set<Long> getAccessibleStoreIds() {
        Long userId = securityUtil.getCurrentUserId();
        if (userId == null) {
            return Collections.emptySet();
        }

        com.foodsave.backend.entity.User user = userRepository.findById(userId).orElse(null);
        if (user == null) {
            return Collections.emptySet();
        }

        List<Store> accessibleStores = user.getRole() == com.foodsave.backend.domain.enums.UserRole.STORE_MANAGER
                ? storeRepository.findAllByManager(user)
                : storeRepository.findByOwnerId(userId);
        return accessibleStores.stream().map(Store::getId).collect(Collectors.toSet());
    }

    private Long getCurrentManagedStoreId(Long managerId) {
        try {
            log.info("DEBUG: Looking for managed store for manager ID: {}", managerId);
            com.foodsave.backend.entity.User manager = userRepository.findById(managerId).orElse(null);
            
            if (manager == null) {
                log.warn("DEBUG: Manager with ID {} not found in database", managerId);
                return null;
            }
            
            log.info("DEBUG: Found manager: id={}, username={}, role={}", 
                manager.getId(), manager.getUsername(), manager.getRole());
            
            // Поиск заведения, которым управляет данный менеджер
            Optional<com.foodsave.backend.entity.Store> storeOpt = 
                storeRepository.findByManager(manager);
            
            if (storeOpt.isPresent()) {
                Long storeId = storeOpt.get().getId();
                log.info("DEBUG: Found managed store: id={}, name={}", storeId, storeOpt.get().getName());
                return storeId;
            } else {
                log.warn("DEBUG: No store found for manager ID: {}", managerId);
                log.info("DEBUG: Checking if manager has stores via findAllByManager...");
                List<com.foodsave.backend.entity.Store> allStores = storeRepository.findAllByManager(manager);
                log.info("DEBUG: Found {} stores via findAllByManager", allStores.size());
                if (!allStores.isEmpty()) {
                    Long storeId = allStores.get(0).getId();
                    log.info("DEBUG: Using first store from list: id={}, name={}", storeId, allStores.get(0).getName());
                    return storeId;
                }
            }
        } catch (Exception e) {
            log.error("Error finding managed store: ", e);
        }
        log.warn("DEBUG: Returning null - no managed store found");
        return null;
    }

    public ProductDTO getProductById(Long id) {
        Product product = productRepository.findById(id)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        if (product.getDeletedAt() != null) {
            throw new EntityNotFoundException("Product not found");
        }
        Set<Long> reservedIds = productAvailabilityService.findReservedProductIds(List.of(id));
        return convertToDTO(product, reservedIds);
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> getProductsByStore(Long storeId, boolean includeUnavailable, Pageable pageable) {
        Store store = storeRepository.findById(storeId)
                .orElseThrow(() -> new EntityNotFoundException("Store not found"));
        
        // Check if current user is manager of this store
        org.springframework.security.core.Authentication authentication = 
            org.springframework.security.core.context.SecurityContextHolder.getContext().getAuthentication();
        
        if (authentication != null && authentication.getPrincipal() instanceof com.foodsave.backend.security.UserPrincipal) {
            com.foodsave.backend.security.UserPrincipal userPrincipal = 
                (com.foodsave.backend.security.UserPrincipal) authentication.getPrincipal();
            
            if (userPrincipal.getRole() == com.foodsave.backend.domain.enums.UserRole.STORE_MANAGER) {
                Long managedStoreId = getCurrentManagedStoreId(userPrincipal.getId());
                // If manager is viewing their own store, show all products (including OUT_OF_STOCK)
                if (managedStoreId != null && managedStoreId.equals(storeId)) {
                    log.info("Manager {} viewing their store {} products", userPrincipal.getId(), storeId);
                    return productRepository.findByStoreId(storeId, pageable)
                            .map(this::convertToDTO);
                }
            }
        }
        
        // For regular users, only show AVAILABLE products (exclude OUT_OF_STOCK)
        if (includeUnavailable) {
            return toCustomerCatalogPage(productRepository.findCustomerCatalogByStoreId(
                    storeId, ProductAvailability.visibilityCutoff(), ProductAvailability.catalogDayStart(),
                    ProductAvailability.currentTimeText(), pageable));
        }
        return productRepository.findActiveAvailableByStoreId(
                        storeId, ProductAvailability.visibilityCutoff(), ProductAvailability.currentTimeText(), pageable)
                .map(this::convertToDTO);
    }

    @Cacheable(value = "categories", key = "'ALL'")
    public List<String> getAllCategories() {
        return categoryRepository.findAll().stream()
                .map(Category::getName)
                .collect(Collectors.toList());
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> getFeaturedProducts(boolean includeUnavailable, Pageable pageable) {
        if (includeUnavailable) {
            return toCustomerCatalogPage(productRepository.findCustomerCatalog(
                    ProductAvailability.visibilityCutoff(), ProductAvailability.catalogDayStart(),
                    ProductAvailability.currentTimeText(), pageable));
        }
        // Return all active products with status AVAILABLE (exclude OUT_OF_STOCK)
        return productRepository.findAllActiveAvailableProducts(
                        ProductAvailability.visibilityCutoff(), ProductAvailability.currentTimeText(), pageable)
                .map(this::convertToDTO);
    }

    /**
     * Boxes that can be booked right now at stores within {@code radiusKm} of the point, nearest first.
     * Uses the same visibility rules as the customer catalog; stores without coordinates are skipped.
     */
    @Transactional(readOnly = true)
    public List<ProductDTO> getNearbyProducts(double latitude, double longitude, double radiusKm, int limit) {
        if (!Double.isFinite(latitude) || !Double.isFinite(longitude)
                || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
            throw new ApiException("Invalid coordinates", HttpStatus.BAD_REQUEST);
        }
        double radius = Math.max(0.2, Math.min(radiusKm, 10.0));
        int size = Math.max(1, Math.min(limit, 100));
        List<Product> available = productRepository.findAllActiveAvailableProducts(
                ProductAvailability.visibilityCutoff(), ProductAvailability.currentTimeText(),
                Pageable.unpaged()).getContent();
        Map<Long, Double> distance = new HashMap<>();
        List<Product> near = new ArrayList<>();
        for (Product product : available) {
            Store store = product.getStore();
            if (store == null || store.getLatitude() == null || store.getLongitude() == null) continue;
            double km = distanceKm(latitude, longitude, store.getLatitude(), store.getLongitude());
            if (km <= radius) {
                distance.put(product.getId(), km);
                near.add(product);
            }
        }
        near.sort(Comparator.comparingDouble(product -> distance.get(product.getId())));
        // drop reserved boxes before taking the nearest N, so the list is full when others are free
        Set<Long> reservedIds = near.isEmpty() ? Collections.emptySet()
                : productAvailabilityService.findReservedProductIds(near.stream().map(Product::getId).toList());
        return near.stream()
                .filter(product -> !reservedIds.contains(product.getId()))
                .limit(size)
                .map(product -> convertToDTO(product, reservedIds))
                .toList();
    }

    static double distanceKm(double lat1, double lon1, double lat2, double lon2) {
        double dLat = Math.toRadians(lat2 - lat1);
        double dLon = Math.toRadians(lon2 - lon1);
        double a = Math.sin(dLat / 2) * Math.sin(dLat / 2)
                + Math.cos(Math.toRadians(lat1)) * Math.cos(Math.toRadians(lat2))
                * Math.sin(dLon / 2) * Math.sin(dLon / 2);
        return 6371.0 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    }

    @Transactional(readOnly = true)
    public Page<ProductDTO> getRecommendedProducts(Pageable pageable) {
        int requestedSize = Math.max(1, Math.min(pageable.getPageSize(), 100));
        int candidateSize = Math.max(100, Math.min(300, requestedSize * 4));
        Page<Product> candidates = productRepository.findCustomerCatalog(
                ProductAvailability.visibilityCutoff(), ProductAvailability.catalogDayStart(),
                ProductAvailability.currentTimeText(), PageRequest.of(0, candidateSize));
        List<ProductDTO> products = new ArrayList<>(toCustomerCatalogPage(candidates).getContent());

        Long userId = securityUtil.getCurrentUserId();
        Set<Long> favoriteProductIds = userId == null
                ? Collections.emptySet()
                : favoriteRepository.findFavoriteProductIds(userId);
        products.forEach(product -> product.setIsFavorite(favoriteProductIds.contains(product.getId())));
        Map<Long, Double> productScores = new HashMap<>();
        Map<Long, Double> storeScores = new HashMap<>();

        if (userId != null) {
            LocalDateTime since = LocalDateTime.now().minusDays(90);
            for (ProductEventRepository.ProductSignalProjection signal
                    : productEventRepository.findProductSignalsForUser(userId, since)) {
                double recency = recommendationRecency(signal.getLastOccurredAt());
                double weight = recommendationEventWeight(signal.getEventType());
                double score = Math.min(signal.getCount() == null ? 0 : signal.getCount(), 12) * weight * recency;
                productScores.merge(signal.getBoxId(), score, Double::sum);
                if (signal.getPartnerId() != null) {
                    storeScores.merge(signal.getPartnerId(), score * 0.18, Double::sum);
                }
            }
        }

        products.sort(Comparator
                .comparingDouble((ProductDTO product) -> recommendationScore(
                        product, favoriteProductIds, productScores, storeScores)).reversed()
                .thenComparing(ProductDTO::getCreatedAt, Comparator.nullsLast(Comparator.reverseOrder())));

        List<ProductDTO> diversified = diversifyRecommendations(products);
        int from = Math.min(pageable.getPageNumber() * requestedSize, diversified.size());
        int to = Math.min(from + requestedSize, diversified.size());
        return new PageImpl<>(diversified.subList(from, to), PageRequest.of(pageable.getPageNumber(), requestedSize),
                candidates.getTotalElements());
    }

    private double recommendationScore(ProductDTO product, Set<Long> favoriteProductIds,
                                       Map<Long, Double> productScores, Map<Long, Double> storeScores) {
        double score = productScores.getOrDefault(product.getId(), 0.0)
                + storeScores.getOrDefault(product.getStoreId(), 0.0);
        if (favoriteProductIds.contains(product.getId())) score += 90;
        if (Boolean.TRUE.equals(product.getCanReserve())) score += 200;
        if (product.getDiscountPercentage() != null) score += Math.min(product.getDiscountPercentage(), 60);
        if (product.getSortOrder() != null) score += Math.max(20 - product.getSortOrder(), 0);
        return score;
    }

    private double recommendationEventWeight(ProductEventType type) {
        return switch (type) {
            case ORDER_COMPLETED, ORDER_PICKED_UP -> 45;
            case RESERVATION_CREATED, RESERVATION_CONFIRMED -> 32;
            case BOX_FAVORITED -> 20;
            case RESERVATION_STARTED, RESERVATION_BUTTON_CLICKED -> 8;
            case BOX_VIEWED -> 2;
            case RESERVATION_CANCELLED_BY_USER, RESERVATION_REJECTED, CUSTOMER_NO_SHOW -> -8;
            default -> 0;
        };
    }

    private double recommendationRecency(LocalDateTime occurredAt) {
        if (occurredAt == null) return 0.5;
        long ageDays = Math.max(0, java.time.Duration.between(occurredAt, LocalDateTime.now()).toDays());
        return Math.max(0.25, 1.0 - Math.min(ageDays, 90) / 120.0);
    }

    private List<ProductDTO> diversifyRecommendations(List<ProductDTO> ranked) {
        List<ProductDTO> remaining = new ArrayList<>(ranked);
        List<ProductDTO> result = new ArrayList<>(ranked.size());
        Map<Long, Integer> storeCounts = new HashMap<>();
        while (!remaining.isEmpty()) {
            int selectedIndex = 0;
            for (int i = 0; i < Math.min(remaining.size(), 12); i++) {
                ProductDTO candidate = remaining.get(i);
                if (storeCounts.getOrDefault(candidate.getStoreId(), 0) < 2) {
                    selectedIndex = i;
                    break;
                }
            }
            ProductDTO selected = remaining.remove(selectedIndex);
            result.add(selected);
            storeCounts.merge(selected.getStoreId(), 1, Integer::sum);
        }
        return result;
    }

    @Caching(evict = {
            @CacheEvict(value = "products", allEntries = true),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true),
            @CacheEvict(value = "categories", allEntries = true)
    })
    public ProductDTO createProduct(ProductDTO productDTO) {
        Store store = storeRepository.findById(productDTO.getStoreId())
                .orElseThrow(() -> new EntityNotFoundException("Store not found"));
        authorizationService.requireCanManageStore(store.getId());
        Category category = categoryRepository.findById(productDTO.getCategoryId())
                .orElseThrow(() -> new EntityNotFoundException("Category not found"));

        Product product = new Product();
        updateProductFromDTO(product, productDTO);
        product.setStore(store);
        product.setCategory(category);
        ProductDTO saved = convertToDTO(productRepository.save(product));
        scheduleNewProductNotification(saved);
        realtimeEventService.broadcast("new-box", saved);
        return saved;
    }

    private void scheduleNewProductNotification(ProductDTO product) {
        if (product == null || product.getId() == null) {
            return;
        }

        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    executeNewProductNotification(product);
                }
            });
            return;
        }

        executeNewProductNotification(product);
    }

    private void executeNewProductNotification(ProductDTO product) {
        try {
            telegramNotificationExecutor.execute(() -> notificationGroupService.collectNewProduct(product));
        } catch (Exception e) {
            log.error("Failed to enqueue new product notification group collection for product id={}, collecting inline",
                    product.getId(), e);
            notificationGroupService.collectNewProduct(product);
        }
    }

    private void sendNewProductNotification(ProductDTO product) {
        if (product == null) return;
        try {
            if (!isProductStillAvailableForNotification(product.getId())) {
                log.info("Skipping stale new product notification for product id={}", product.getId());
                return;
            }

            java.util.List<com.foodsave.backend.entity.User> telegramUsers = userRepository.findByTelegramUserTrue();
            if (telegramUsers.isEmpty()) return;

            BigDecimal originalPrice = product.getOriginalPrice();
            BigDecimal discountedPrice = product.getPrice() != null ? product.getPrice() : BigDecimal.ZERO;
            Double discountPct = product.getDiscountPercentage();
            String storeName = product.getStoreName() != null ? product.getStoreName() : "";

            StringBuilder text = new StringBuilder();
            text.append("<b>").append(escapeTelegramHtml(product.getName())).append("</b>\n");
            if (storeName != null && !storeName.isBlank()) {
                text.append(escapeTelegramHtml(storeName)).append("\n");
            }
            text.append("\n");

            if (originalPrice != null && originalPrice.compareTo(BigDecimal.ZERO) > 0) {
                text.append("Цена: ").append(formatNotifPrice(discountedPrice))
                    .append("  <s>").append(formatNotifPrice(originalPrice)).append("</s>\n");
                BigDecimal savings = originalPrice.subtract(discountedPrice);
                if (savings.compareTo(BigDecimal.ZERO) > 0) {
                    text.append("Экономия: ").append(formatNotifPrice(savings)).append("\n");
                }
                if (discountPct != null && discountPct > 0) {
                    text.append("Скидка: ").append(String.format("%.0f", discountPct)).append("%\n");
                }
            } else {
                text.append("Цена: ").append(formatNotifPrice(discountedPrice)).append("\n");
            }

            String productUrl = telegramBotService.resolveButtonUrl("/details/" + product.getId());

            int sentCount = 0;
            int failedCount = 0;
            int eligibleCount = 0;

            for (com.foodsave.backend.entity.User user : telegramUsers) {
                if (user.getTelegramUserId() == null) continue;
                if (!notificationSettingsRepository.findByUser(user)
                        .map(com.foodsave.backend.entity.NotificationSettings::isPromotions)
                        .orElse(true)) continue;
                eligibleCount++;
                try {
                    // Product image URLs are not consistently fetchable by Telegram.
                    // Send the notification as text so a broken image cannot drop it.
                    boolean sent = telegramBotService.sendMessage(
                            user.getTelegramUserId(),
                            new TelegramBotService.TelegramMessagePayload(
                                    text.toString(), null, "Забронировать", productUrl
                            )
                    );
                    if (sent) {
                        sentCount++;
                    } else {
                        failedCount++;
                    }
                } catch (Exception e) {
                    failedCount++;
                    log.warn("Failed to notify user {} about new product", user.getTelegramUserId(), e);
                }
            }
            log.info("New product notification for product {} finished: eligible={}, sent={}, failed={}, telegramUsers={}",
                    product.getId(), eligibleCount, sentCount, failedCount, telegramUsers.size());
        } catch (Exception e) {
            log.error("Failed to send new product notifications", e);
        }
    }

    private boolean isProductStillAvailableForNotification(Long productId) {
        if (productId == null) {
            return false;
        }

        return productRepository.findById(productId)
                .map(currentProduct ->
                        Boolean.TRUE.equals(currentProduct.getActive()) &&
                        currentProduct.getStatus() == ProductStatus.AVAILABLE &&
                        currentProduct.getStockQuantity() != null &&
                        currentProduct.getStockQuantity() > 0 &&
                        (currentProduct.getExpiryDate() == null || currentProduct.getExpiryDate().isAfter(java.time.LocalDateTime.now()))
                )
                .orElse(false);
    }

    private String escapeTelegramHtml(String value) {
        if (value == null) return "";
        return value.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;");
    }

    private String formatNotifPrice(BigDecimal value) {
        if (value == null) return "0 ₸";
        String formatted = String.format(java.util.Locale.US, "%,.0f ₸", value.doubleValue());
        return formatted.replace(',', ' ');
    }

    @Caching(evict = {
            @CacheEvict(value = "products", key = "#id"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public ProductDTO updateProduct(Long id, ProductDTO productDTO) {
        Product product = productRepository.findByIdForUpdate(id)
                .filter(p -> p.getDeletedAt() == null)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        Long previousStoreId = product.getStore().getId();
        authorizationService.requireCanManageStore(previousStoreId);
        Store targetStore = storeRepository.findById(productDTO.getStoreId())
                .orElseThrow(() -> new EntityNotFoundException("Store not found"));
        authorizationService.requireCanManageStore(targetStore.getId());
        Category category = categoryRepository.findById(productDTO.getCategoryId())
                .orElseThrow(() -> new EntityNotFoundException("Category not found"));
        
        updateProductFromDTO(product, productDTO);
        product.setStore(targetStore);
        product.setCategory(category);
        Product savedProduct = productRepository.saveAndFlush(product);
        log.info("Product {} store updated: {} -> {}", id, previousStoreId, savedProduct.getStore().getId());
        return convertToDTO(savedProduct);
    }

    @Caching(evict = {
            @CacheEvict(value = "products", key = "#id"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public void deleteProduct(Long id) {
        Product product = productRepository.findByIdForUpdate(id)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        authorizationService.requireCanManageStore(product.getStore().getId());
        if (product.getDeletedAt() != null) {
            return;
        }
        product.setDeletedAt(ProductAvailability.now());
        product.setActive(false);
        product.setStatus(ProductStatus.DISCONTINUED);
        // Do not change stock, images, orders, or notification relationships.
        productRepository.saveAndFlush(product);
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> searchProducts(String query, boolean includeUnavailable, Pageable pageable) {
        if (includeUnavailable) {
            return toCustomerCatalogPage(productRepository.searchCustomerCatalog(
                    query, ProductAvailability.visibilityCutoff(), ProductAvailability.catalogDayStart(),
                    ProductAvailability.currentTimeText(), pageable));
        }
        return productRepository.searchProducts(
                        query, ProductAvailability.visibilityCutoff(), ProductAvailability.currentTimeText(), pageable)
                .map(this::convertToDTO);
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> getProductsByCategory(Long categoryId, Pageable pageable) {
        Category category = categoryRepository.findById(categoryId)
                .orElseThrow(() -> new EntityNotFoundException("Category not found"));
        return productRepository.findByCategory(category, pageable)
                .map(this::convertToDTO);
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> getDiscountedProducts(Pageable pageable) {
        return productRepository.findByDiscountPercentageGreaterThan(0.0, pageable)
                .map(this::convertToDTO);
    }

    // Note: Page objects don't cache well with Redis due to serialization issues
    public Page<ProductDTO> getLowStockProducts(Integer threshold, Pageable pageable) {
        return productRepository.findByStockQuantityLessThanEqual(threshold, pageable)
                .map(this::convertToDTO);
    }

    public Page<ProductDTO> getExpiringProducts(Pageable pageable) {
        return productRepository.findByExpiryDateIsNotNull(pageable)
                .map(this::convertToDTO);
    }

    @Caching(evict = {
            @CacheEvict(value = "products", key = "#id"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public ProductDTO updateProductStatus(Long id, ProductStatus status) {
        Product product = productRepository.findByIdForUpdate(id)
                .filter(p -> p.getDeletedAt() == null)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        authorizationService.requireCanManageStore(product.getStore().getId());
        product.setStatus(status);
        // A manual withdrawal must remain distinct from stock exhausted by reservations.
        if (status != null) product.setActive(status == ProductStatus.AVAILABLE);
        return convertToDTO(productRepository.save(product));
    }

    /**
     * Update stock quantity for a product
     */
    @Caching(evict = {
            @CacheEvict(value = "products", key = "#productId"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public ProductDTO updateStockQuantity(Long productId, Integer newQuantity) {
        Product product = productRepository.findByIdForUpdate(productId)
                .filter(p -> p.getDeletedAt() == null)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        authorizationService.requireCanManageStore(product.getStore().getId());
        
        if (newQuantity < 0) {
            throw new IllegalArgumentException("Stock quantity cannot be negative");
        }
        
        product.setStockQuantity(newQuantity);
        return convertToDTO(productRepository.save(product));
    }

    @Caching(evict = {
            @CacheEvict(value = "products", key = "#productId"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public ProductDTO updateProductPrices(Long productId,
                                          BigDecimal originalPrice,
                                          BigDecimal discountedPrice) {
        Product product = productRepository.findByIdForUpdate(productId)
                .filter(p -> p.getDeletedAt() == null)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        authorizationService.requireCanManageStore(product.getStore().getId());

        if (discountedPrice == null || discountedPrice.compareTo(BigDecimal.ZERO) <= 0) {
            throw new IllegalArgumentException("Цена со скидкой должна быть больше нуля");
        }

        if (originalPrice != null && originalPrice.compareTo(BigDecimal.ZERO) <= 0) {
            throw new IllegalArgumentException("Цена без скидки должна быть больше нуля");
        }

        product.setPrice(discountedPrice);
        product.setOriginalPrice(originalPrice);
        product.setDiscountPercentage(calculateDiscountPercentage(originalPrice, discountedPrice));

        return convertToDTO(productRepository.save(product));
    }

    /**
     * Reduce stock quantity by specified amount
     */
    @Deprecated
    @Caching(evict = {
            @CacheEvict(value = "products", key = "#productId"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public ProductDTO reduceStockQuantity(Long productId, Integer quantity) {
        int normalizedQuantity = (quantity != null && quantity > 0) ? quantity : 1;
        Product product = decreaseStockWithLock(productId, normalizedQuantity);
        return convertToDTO(product);
    }

    @Caching(evict = {
            @CacheEvict(value = "products", key = "#productId"),
            @CacheEvict(value = "productsByStore", allEntries = true),
            @CacheEvict(value = "featuredProducts", allEntries = true),
            @CacheEvict(value = "discountedProducts", allEntries = true)
    })
    public Product reserveProductStock(Long productId, int quantity) {
        return decreaseStockWithLock(productId, quantity);
    }

    /**
     * Check if product has sufficient stock
     */
    public boolean hasSufficientStock(Long productId, Integer requiredQuantity) {
        Product product = productRepository.findById(productId)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));
        if (!ProductAvailability.isAvailable(product)) {
            return false;
        }
        int requested = requiredQuantity != null ? requiredQuantity : 0;
        int available = product.getStockQuantity() != null ? product.getStockQuantity() : 0;
        return available >= requested;
    }

    private Product decreaseStockWithLock(Long productId, int quantity) {
        if (quantity <= 0) {
            throw new IllegalArgumentException("Requested quantity must be greater than zero");
        }

        Product product = productRepository.findByIdForUpdate(productId)
                .orElseThrow(() -> new EntityNotFoundException("Product not found"));

        // Check the branch schedule under the stock lock, independently of optional
        // sale/pickup deadlines and the catalogue's advance-publication rules.
        if (!ProductAvailability.isStoreOpen(product.getStore())) {
            throw new ApiException("Заведение закрыто. Забронировать бокс можно в часы работы", HttpStatus.CONFLICT);
        }

        // Re-check product availability while holding the row lock.
        if (!ProductAvailability.isAvailable(product)) {
            throw new IllegalStateException("Этот продукт недоступен для бронирования");
        }

        int currentStock = product.getStockQuantity() != null ? product.getStockQuantity() : 0;
        if (currentStock < quantity) {
            log.warn("Insufficient stock for product {} (requested={}, available={})",
                    productId, quantity, currentStock);
            throw new InsufficientStockException(String.format(
                    "Недостаточно остатков: доступно %d, запрошено %d", currentStock, quantity));
        }

        product.setStockQuantity(currentStock - quantity);
        return productRepository.save(product);
    }

    private ProductDTO convertToDTO(Product product) {
        return convertToDTO(product, Collections.emptySet());
    }

    private Page<ProductDTO> toCustomerCatalogPage(Page<Product> products) {
        List<Long> ids = products.getContent().stream().map(Product::getId).toList();
        Set<Long> reservedIds = ids.isEmpty()
                ? Collections.emptySet()
                : productAvailabilityService.findReservedProductIds(ids);
        List<ProductDTO> content = products.getContent().stream()
                .map(product -> convertToDTO(product, reservedIds))
                .toList();
        return new PageImpl<>(content, products.getPageable(), products.getTotalElements());
    }

    private ProductDTO convertToDTO(Product product, Set<Long> reservedIds) {
        BigDecimal discountedPrice = product.getPrice() != null ? product.getPrice() : BigDecimal.ZERO;
        BigDecimal originalPrice = product.getOriginalPrice();
        Double discountPercentage = product.getDiscountPercentage();
        Integer stockQuantity = product.getStockQuantity() != null ? product.getStockQuantity() : 0;
        List<String> storedImages = product.getImages() != null ? product.getImages() : Collections.emptyList();
        List<ProductGalleryImageDTO> galleryImages = resolveGalleryImages(product, storedImages);
        List<String> images = galleryImages.isEmpty()
                ? storedImages
                : galleryImages.stream().map(ProductGalleryImageDTO::getUrl).toList();
        boolean isAvailable = ProductAvailability.isAvailable(product);
        ProductAvailabilityState availabilityState = productAvailabilityService.resolve(product, reservedIds);

        return ProductDTO.builder()
                .id(product.getId())
                .name(product.getName())
                .description(product.getDescription())
                .price(discountedPrice)
                .originalPrice(originalPrice)
                .discountPercentage(discountPercentage)
                .stockQuantity(stockQuantity)
                .sortOrder(product.getSortOrder())
                .storeId(product.getStore().getId())
                .storeName(product.getStore().getName())
                .storeLogo(product.getStore().getLogo())
                .storeAddress(product.getStore().getAddress())
                .storeLatitude(product.getStore().getLatitude())
                .storeLongitude(product.getStore().getLongitude())
                .categoryId(product.getCategory().getId())
                .categoryName(product.getCategory().getName())
                .images(images)
                .galleryImages(galleryImages)
                .expiryDate(product.getExpiryDate())
                .status(product.getStatus())
                .active(product.getActive())
                // Computed properties for frontend compatibility
                .isAvailable(isAvailable)
                .canReserve(productAvailabilityService.canReserve(availabilityState))
                .availabilityState(availabilityState)
                .availableQuantity(stockQuantity)
                .imageUrl(!images.isEmpty() ? images.get(0) : null)
                .expirationDate(product.getExpiryDate() != null ? product.getExpiryDate().toString() : null)
                .isFeatured(discountPercentage != null && discountPercentage > 0)
                .rating(0.0) // Default rating for now
                .createdAt(product.getCreatedAt() != null ? product.getCreatedAt().toString() : null)
                .updatedAt(product.getUpdatedAt() != null ? product.getUpdatedAt().toString() : null)
                .build();
    }

    private Double calculateDiscountPercentage(BigDecimal originalPrice, BigDecimal discountedPrice) {
        if (originalPrice == null || originalPrice.compareTo(BigDecimal.ZERO) <= 0) {
            return null;
        }
        if (discountedPrice == null || discountedPrice.compareTo(BigDecimal.ZERO) <= 0) {
            return null;
        }
        if (discountedPrice.compareTo(originalPrice) >= 0) {
            return 0.0;
        }
        BigDecimal discount = originalPrice.subtract(discountedPrice)
                .divide(originalPrice, 4, java.math.RoundingMode.HALF_UP)
                .multiply(BigDecimal.valueOf(100));
        return discount.doubleValue();
    }

    private void updateProductFromDTO(Product product, ProductDTO dto) {
        product.setName(dto.getName());
        product.setDescription(dto.getDescription());
        
        // Set original price and discount percentage
        BigDecimal originalPrice = dto.getOriginalPrice() != null ? dto.getOriginalPrice() : product.getOriginalPrice();
        Double discountPercentage = dto.getDiscountPercentage() != null 
                ? dto.getDiscountPercentage() 
                : product.getDiscountPercentage();
        
        product.setOriginalPrice(originalPrice);
        product.setDiscountPercentage(discountPercentage);
        
        // Auto-calculate price from originalPrice and discountPercentage
        BigDecimal calculatedPrice = calculateDiscountedPrice(originalPrice, discountPercentage);
        product.setPrice(calculatedPrice);
        
        product.setStockQuantity(resolveStockQuantity(dto.getStockQuantity(), product.getStockQuantity()));
        if (dto.getSortOrder() != null) {
            product.setSortOrder(Math.max(dto.getSortOrder(), 0));
        } else if (product.getSortOrder() == null) {
            product.setSortOrder(0);
        }
        if (dto.getGalleryImages() != null) {
            List<ProductGalleryImage> galleryImages = dto.getGalleryImages().stream()
                    .filter(image -> image != null && image.getUrl() != null && !image.getUrl().isBlank() && image.getType() != null)
                    .limit(15)
                    .map(ProductGalleryImageDTO::toEntity)
                    .sorted(Comparator.comparingInt(image -> image.getType().ordinal()))
                    .toList();
            product.setGalleryImages(new ArrayList<>(galleryImages));
            product.setImages(new ArrayList<>(galleryImages.stream().map(ProductGalleryImage::getUrl).toList()));
        } else if (dto.getImages() != null && !dto.getImages().equals(product.getImages())) {
            // A client that only knows the plain list changed the photos: the typed gallery no longer matches.
            product.setImages(dto.getImages());
            product.setGalleryImages(new ArrayList<>());
        } else if (product.getImages() == null) {
            product.setImages(new ArrayList<>());
        }
        product.setExpiryDate(dto.getExpiryDate());
        product.setStatus(dto.getStatus());
        product.setActive(dto.getActive());
        // Explicit staff status takes precedence over automatic stock-based availability.
        if (dto.getStatus() != null && dto.getStatus() != ProductStatus.AVAILABLE) {
            product.setStatus(dto.getStatus());
            product.setActive(false);
        }
    }

    private List<ProductGalleryImageDTO> resolveGalleryImages(Product product, List<String> images) {
        if (product.getGalleryImages() != null && !product.getGalleryImages().isEmpty()) {
            return product.getGalleryImages().stream()
                    .map(ProductGalleryImageDTO::fromEntity)
                    .toList();
        }

        List<ProductGalleryImageDTO> gallery = new ArrayList<>();
        for (int index = 0; index < images.size(); index++) {
            // Old products only have a plain list: we can't know which photo shows the inside,
            // so all of them stay cover photos instead of getting a wrong «Внутри/Снаружи» label.
            com.foodsave.backend.domain.enums.ProductImageType type =
                    com.foodsave.backend.domain.enums.ProductImageType.COVER;
            gallery.add(ProductGalleryImageDTO.builder().url(images.get(index)).type(type).build());
        }
        return gallery;
    }
    
    /**
     * Calculate discounted price from original price and discount percentage
     * Formula: price = originalPrice * (1 - discountPercentage/100)
     */
    private BigDecimal calculateDiscountedPrice(BigDecimal originalPrice, Double discountPercentage) {
        if (originalPrice == null) {
            return BigDecimal.ZERO;
        }
        
        if (discountPercentage == null || discountPercentage <= 0) {
            // No discount, return original price
            return originalPrice;
        }
        
        // Calculate discount: price = originalPrice * (1 - discountPercentage/100)
        BigDecimal discountMultiplier = BigDecimal.ONE.subtract(
            BigDecimal.valueOf(discountPercentage).divide(BigDecimal.valueOf(100), 4, java.math.RoundingMode.HALF_UP)
        );
        
        return originalPrice.multiply(discountMultiplier).setScale(2, java.math.RoundingMode.HALF_UP);
    }

    private Integer resolveStockQuantity(Integer requestedQuantity, Integer currentQuantity) {
        if (requestedQuantity != null) {
            return Math.max(requestedQuantity, 0);
        }
        return currentQuantity;
    }
}
