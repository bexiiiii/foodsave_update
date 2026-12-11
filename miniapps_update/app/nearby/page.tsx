"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { MapPin } from "lucide-react";
import BackButton from "../../components/BackButton";
import ProductAvailabilityBadge from "../../components/ProductAvailabilityBadge";
import { useTelegram } from "../../hooks/useTelegram";
import { useTranslation } from "../../hooks/useTranslation";
import { apiClient, isProductDisplayableInMiniApp, Product } from "../../lib/api";
import { readSavedLocation, requestCurrentLocation, UserLocation } from "../../lib/location";
import { formatPrice } from "../../lib/pricing";

const NEARBY_RADIUS_KM = 2;

const distanceKm = (from: UserLocation, product: Product) => {
  if (typeof product.storeLatitude !== "number" || typeof product.storeLongitude !== "number") return null;
  const rad = (value: number) => (value * Math.PI) / 180;
  const dLat = rad(product.storeLatitude - from.latitude);
  const dLon = rad(product.storeLongitude - from.longitude);
  const a = Math.sin(dLat / 2) ** 2
    + Math.cos(rad(from.latitude)) * Math.cos(rad(product.storeLatitude)) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
};

const formatDistance = (km: number | null) => {
  if (km === null) return null;
  return km < 1 ? `${Math.max(1, Math.round(km * 1000))} м` : `${km.toFixed(1)} км`;
};

export default function NearbyPage() {
  useTelegram();
  const { t } = useTranslation();
  const [location, setLocation] = useState<UserLocation | null>(null);
  const [products, setProducts] = useState<Product[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "no-location">("loading");

  useEffect(() => {
    const saved = readSavedLocation();
    if (saved) setLocation(saved);
    else setStatus("no-location");
  }, []);

  useEffect(() => {
    if (!location) return;
    let cancelled = false;
    setStatus("loading");
    void apiClient.getNearbyProducts(location.latitude, location.longitude, NEARBY_RADIUS_KM, 50).then((items) => {
      if (cancelled) return;
      setProducts(items.filter(isProductDisplayableInMiniApp));
      setStatus("ready");
    });
    return () => {
      cancelled = true;
    };
  }, [location]);

  const askLocation = async () => {
    try {
      setLocation(await requestCurrentLocation());
    } catch {
      setStatus("no-location");
    }
  };

  return (
    <div className="fs-page-wide min-h-screen bg-white pb-20" style={{ fontFamily: "Inter, system-ui, sans-serif" }}>
      <div className="px-4 pt-4 pb-4 border-b border-gray-100">
        <div className="flex items-center gap-4">
          <BackButton fallback="/" />
          <h1 className="text-xl font-bold text-black font-inter">{t("nearbyPageTitle")}</h1>
        </div>
      </div>

      {status === "no-location" && (
        <div className="px-4 mt-8 text-center">
          <p className="text-sm text-black/60 font-inter">{t("nearbyNeedLocation")}</p>
          <button
            type="button"
            onClick={askLocation}
            className="mt-4 inline-flex h-11 items-center gap-2 rounded-full bg-[#4CAD73] px-5 text-sm font-bold text-white font-inter"
          >
            <MapPin className="h-4 w-4" />
            {t("nearbyShareLocation")}
          </button>
        </div>
      )}

      {status === "loading" && (
        <div className="px-4 mt-6 grid grid-cols-2 gap-4">
          {[0, 1, 2, 3].map((key) => (
            <div key={key} className="aspect-square animate-pulse rounded-2xl bg-gray-100" />
          ))}
        </div>
      )}

      {status === "ready" && products.length === 0 && (
        <p className="px-4 mt-8 text-center text-sm text-black/60 font-inter">
          {t("nearbyEmpty").replace("{km}", String(NEARBY_RADIUS_KM))}
        </p>
      )}

      {status === "ready" && products.length > 0 && (
        <div className="px-4 mt-6 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
          {products.map((product) => {
            const distance = location ? formatDistance(distanceKm(location, product)) : null;
            return (
              <Link key={product.id} href={`/details/${product.id}`} className="block">
                <div className="relative aspect-square overflow-hidden rounded-2xl bg-gray-100 p-3">
                  {product.imageUrl ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={product.imageUrl} alt={product.name} className="h-full w-full rounded-xl object-cover" />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center rounded-xl bg-[#4CAD73]">
                      <span className="text-xl font-bold text-white font-inter">FS</span>
                    </div>
                  )}
                  {distance && (
                    <span className="absolute left-2 top-2 rounded-lg bg-white/90 px-2 py-1 text-xs font-bold text-[#4CAD73] font-inter">
                      {distance}
                    </span>
                  )}
                  <ProductAvailabilityBadge product={product} />
                </div>
                <p className="mt-2 text-sm font-medium text-black line-clamp-2 font-inter">{product.name}</p>
                {product.storeName && <p className="text-xs text-black/50 font-inter">{product.storeName}</p>}
                <p className="mt-1 text-base font-bold text-black font-inter">
                  {formatPrice(product.price || product.discountedPrice || product.originalPrice)}
                </p>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
