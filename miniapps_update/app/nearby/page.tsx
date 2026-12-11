"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ChevronRight, LoaderCircle, LocateFixed } from "lucide-react";
import BackButton from "../../components/BackButton";
import ProductAvailabilityBadge from "../../components/ProductAvailabilityBadge";
import { useTelegram } from "../../hooks/useTelegram";
import { useTranslation } from "../../hooks/useTranslation";
import { apiClient, isProductDisplayableInMiniApp, Product, resolveImageUrl } from "../../lib/api";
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

const formatDistance = (km: number | null, meters: string, kilometers: string) => {
  if (km === null) return null;
  return km < 1 ? `${Math.max(1, Math.round(km * 1000))} ${meters}` : `${km.toFixed(1)} ${kilometers}`;
};

export default function NearbyPage() {
  useTelegram();
  const { t } = useTranslation();
  const [location, setLocation] = useState<UserLocation | null>(null);
  const [products, setProducts] = useState<Product[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "no-location">("loading");
  const [locating, setLocating] = useState(false);
  const [brokenPhotos, setBrokenPhotos] = useState<number[]>([]);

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
    if (locating) return;
    setLocating(true);
    try {
      const next = await requestCurrentLocation();
      setLocation(next);
      // keep the server point fresh too: nearby notifications in the bot use it
      void apiClient.updateMyLocation(next.latitude, next.longitude, next.accuracyMeters)
        .catch((error: unknown) => console.warn("Location sync skipped:", error));
    } catch {
      setStatus("no-location");
    } finally {
      setLocating(false);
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
        <div className="px-4 mt-6">
          <button
            type="button"
            onClick={askLocation}
            disabled={locating}
            className="flex min-h-14 w-full items-center gap-3 rounded-2xl border border-black/[0.06] bg-white px-4 py-3 text-left text-[#1B2A22] font-inter"
          >
            {locating
              ? <LoaderCircle aria-hidden="true" className="h-5 w-5 shrink-0 animate-spin text-[#367e53]" />
              : <LocateFixed aria-hidden="true" className="h-5 w-5 shrink-0 text-[#367e53]" />}
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold">{t("nearbyShareLocation")}</span>
              <span className="block text-xs text-black/60">{t("nearbyNeedLocation").replace("{km}", String(NEARBY_RADIUS_KM))}</span>
            </span>
            <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-black/45" />
          </button>
        </div>
      )}

      {status === "loading" && (
        <div className="px-4 mt-6 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((key) => (
            <div key={key}>
              <div className="aspect-square animate-pulse rounded-2xl bg-black/5" />
              <div className="mt-2 h-4 w-3/4 animate-pulse rounded bg-black/5" />
            </div>
          ))}
        </div>
      )}

      {status === "ready" && products.length === 0 && (
        <p className="px-4 mt-8 text-center text-sm text-black/50 font-inter">
          {t("nearbyEmpty")}
        </p>
      )}

      {status === "ready" && products.length > 0 && (
        <div className="px-4 mt-6 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4">
          {products.map((product) => {
            const distance = location ? formatDistance(distanceKm(location, product), t("unitMeters"), t("unitKilometers")) : null;
            const photo = brokenPhotos.includes(product.id) ? null : resolveImageUrl(product.imageUrl);
            const hasDiscount = Boolean(product.discountPercentage && product.discountPercentage > 0);
            return (
              <Link key={product.id} href={`/details/${product.id}`} className="block hover:scale-105 transition-transform duration-200">
                <div className="bg-gray-100 rounded-2xl p-3 aspect-square relative overflow-hidden">
                  {photo ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={photo}
                      alt={product.name}
                      className="w-full h-full object-cover rounded-xl"
                      onError={() => setBrokenPhotos(previous => [...previous, product.id])}
                    />
                  ) : (
                    <div className="w-full h-full bg-[#4CAD73] rounded-xl flex items-center justify-center">
                      <span className="text-white text-xl font-bold font-inter">FS</span>
                    </div>
                  )}
                  {hasDiscount && (
                    <div className="absolute top-2 left-2 bg-red-500 text-white text-xs font-bold px-2 py-1 rounded-lg font-inter">
                      -{product.discountPercentage}%
                    </div>
                  )}
                  <ProductAvailabilityBadge product={product} />
                </div>
                <div className="mt-2">
                  <p className="text-sm font-medium text-black font-inter line-clamp-2">{product.name}</p>
                  <div className="flex items-center gap-2 mt-1">
                    <p className="text-base font-bold text-black font-inter">
                      {formatPrice(product.price || product.discountedPrice || product.originalPrice)}
                    </p>
                    {hasDiscount && (
                      <p className="text-sm text-black/50 line-through font-inter">{formatPrice(product.originalPrice)}</p>
                    )}
                  </div>
                  <p className="text-xs text-black/50 font-inter mt-1">
                    {[product.storeName, distance].filter(Boolean).join(" · ")}
                  </p>
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
