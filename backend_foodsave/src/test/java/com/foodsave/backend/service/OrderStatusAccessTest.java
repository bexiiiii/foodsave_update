package com.foodsave.backend.service;

import com.foodsave.backend.entity.Order;
import com.foodsave.backend.entity.Store;
import com.foodsave.backend.repository.OrderRepository;
import com.foodsave.backend.security.AuthorizationService;
import org.junit.jupiter.api.Test;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/** Changing an order's status is allowed only for the order's own store (or a super admin). */
class OrderStatusAccessTest {

    private final OrderRepository orders = mock(OrderRepository.class);
    private final AuthorizationService auth = mock(AuthorizationService.class);
    private final OrderService service = mock(OrderService.class, org.mockito.Mockito.CALLS_REAL_METHODS);

    private void wire(long storeId) {
        ReflectionTestUtils.setField(service, "orderRepository", orders);
        ReflectionTestUtils.setField(service, "authorizationService", auth);
        Store store = new Store();
        store.setId(storeId);
        Order order = new Order();
        order.setId(1L);
        order.setStore(store);
        when(orders.findById(1L)).thenReturn(Optional.of(order));
    }

    @Test
    void foreignStoreIsRefused() {
        wire(9L);
        doThrow(new AccessDeniedException("no")).when(auth).requireCanManageStore(9L);
        assertThrows(AccessDeniedException.class, () -> service.requireCanManageOrder(1L));
    }

    @Test
    void ownStoreIsAllowed() {
        wire(7L);
        assertDoesNotThrow(() -> service.requireCanManageOrder(1L));
        verify(auth).requireCanManageStore(7L);
    }
}
