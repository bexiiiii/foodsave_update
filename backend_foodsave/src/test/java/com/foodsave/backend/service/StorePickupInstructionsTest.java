package com.foodsave.backend.service;

import com.foodsave.backend.dto.StoreDTO;
import com.foodsave.backend.entity.Store;
import org.junit.jupiter.api.Test;

import java.lang.reflect.Method;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

/** Clients that do not know the field must not wipe it; an empty string clears it on purpose. */
class StorePickupInstructionsTest {

    private static void apply(Store store, StoreDTO dto) throws Exception {
        Method m = StoreService.class.getDeclaredMethod("applyPickupInstructions", Store.class, StoreDTO.class);
        m.setAccessible(true);
        m.invoke(null, store, dto);
    }

    @Test
    void missingFieldKeepsSavedValue() throws Exception {
        Store store = new Store();
        store.setPickupInstructions("2 подъезд");
        apply(store, new StoreDTO());
        assertEquals("2 подъезд", store.getPickupInstructions());
    }

    @Test
    void valueIsTrimmedAndBlankClears() throws Exception {
        Store store = new Store();
        StoreDTO dto = new StoreDTO();
        dto.setPickupInstructions("  вывеска Red Chocoberry ");
        apply(store, dto);
        assertEquals("вывеска Red Chocoberry", store.getPickupInstructions());
        dto.setPickupInstructions("   ");
        apply(store, dto);
        assertNull(store.getPickupInstructions());
    }

    @Test
    void dtoCarriesTheFieldBack() {
        Store store = new Store();
        store.setPickupInstructions("4 этаж");
        assertEquals("4 этаж", StoreDTO.fromEntity(store).getPickupInstructions());
    }
}
