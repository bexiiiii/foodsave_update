package com.foodsave.backend.entity;

import com.foodsave.backend.domain.enums.ProductImageType;
import com.foodsave.backend.dto.ProductGalleryImageDTO;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ProductPhotosTest {

    private static ProductGalleryImage photo(String url, ProductImageType type) {
        ProductGalleryImage image = new ProductGalleryImage();
        image.setUrl(url);
        image.setType(type);
        return image;
    }

    @Test
    void coverPhotoComesFromTheTypedGallery() {
        Product product = new Product();
        product.setImages(new ArrayList<>(List.of("inside.jpg", "cover.jpg")));
        product.setGalleryImages(new ArrayList<>(List.of(
                photo("inside.jpg", ProductImageType.INSIDE), photo("cover.jpg", ProductImageType.COVER))));
        assertEquals("cover.jpg", product.getFirstImage());
    }

    @Test
    void plainListStillGivesItsFirstPhoto() {
        Product product = new Product();
        product.setImages(new ArrayList<>(List.of("a.jpg", "b.jpg")));
        product.setGalleryImages(new ArrayList<>());
        assertEquals("a.jpg", product.getFirstImage());
    }

    @Test
    void oldPhotoListIsNotGuessedAsInsideOrOutside() {
        Product product = new Product();
        product.setImages(new ArrayList<>(List.of("a.jpg", "b.jpg", "c.jpg")));
        product.setGalleryImages(new ArrayList<>());
        product.setStore(new Store());
        product.setCategory(new Category());
        List<ProductGalleryImageDTO> gallery = com.foodsave.backend.dto.ProductDTO.fromEntity(product).getGalleryImages();
        assertEquals(3, gallery.size());
        gallery.forEach(image -> assertEquals(ProductImageType.COVER, image.getType()));
    }
}
