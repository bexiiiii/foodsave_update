package com.foodsave.backend.service;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class NearbyDistanceTest {
    @Test
    void distanceBetweenTwoAstanaPoints() {
        // Bayterek -> Khan Shatyr, about 2.0 km
        double km = ProductService.distanceKm(51.128207, 71.430411, 51.132530, 71.403644);
        assertTrue(km > 1.8 && km < 2.1, "got " + km);
        assertEquals(0.0, ProductService.distanceKm(51.1, 71.4, 51.1, 71.4), 1e-9);
    }
}
