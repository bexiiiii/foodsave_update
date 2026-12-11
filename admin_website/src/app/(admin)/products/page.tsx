"use client";

import React, { useState, useEffect, useRef } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'react-hot-toast';
import { Skeleton } from '@/components/ui/skeleton';
import { Input } from '@/components/ui/input';
import { validateImageFile } from '@/utils/fileValidation';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table";
import { Modal } from "@/components/ui/modal";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import ProtectedRoute from '@/components/ProtectedRoute';
import { useModal } from '@/hooks/useModal';
import { ProductService } from '@/services/productService';
import { communicationsApi, storeApi } from '@/services/api';
import { categoryApi } from '@/services/api/categories';
import { ProductDTO, ProductCreateRequest, ProductUpdateRequest, ProductStats, ProductGalleryImage, ProductImageType } from '@/types/product';
import { StoreDTO, CategoryDTO, PageableResponse } from '@/types/api';
import { ValidationError } from '@/utils/validation';
import { adminProductStatus } from '@/utils/adminProductFilters';
import { formatCurrency } from '@/utils/currency';
import { FileUploadService } from '@/services/fileUploadService';
import { CheckIcon, ClockIcon, XMarkIcon, ClipboardDocumentIcon, PlusIcon, MagnifyingGlassIcon, PencilIcon, TrashIcon, ChartBarIcon } from '@heroicons/react/24/outline';
import { RoleGuard } from '@/components/auth/RoleGuard';
import { Permission } from '@/types/permission';

interface ProductFormData {
    name: string;
    description: string;
    originalPrice: number;
    discountPercentage: number;
    stockQuantity: number;
    storeId: number | null;
    categoryId: number | null;
    galleryImages: Array<ProductGalleryImage & { file?: File }>;
    expiryDate: string;
    status: ProductDTO['status'];
    active: boolean;
}

const PRODUCT_STATUSES = [
    { value: 'AVAILABLE', label: 'В наличии', color: 'bg-green-100 text-green-800' },
    { value: 'OUT_OF_STOCK', label: 'Нет в наличии', color: 'bg-red-100 text-red-800' },
    { value: 'DISCONTINUED', label: 'Снят с производства', color: 'bg-gray-100 text-gray-800' },
    { value: 'HIDDEN', label: 'Скрыт', color: 'bg-gray-100 text-gray-800' },
    { value: 'EXPIRED', label: 'Истёк срок', color: 'bg-gray-100 text-gray-800' },
    { value: 'PENDING', label: 'В ожидании', color: 'bg-yellow-100 text-yellow-800' }
];

const DISPLAY_STATUSES = [
    ...PRODUCT_STATUSES,
    { value: 'RESERVED', label: 'Забронировано', color: 'fs-reserved-badge' },
];

function productStatusView(product: ProductDTO) {
    const value = adminProductStatus(product);
    const badge = DISPLAY_STATUSES.find(status => status.value === value)
        ?? { label: 'Неизвестный статус', color: 'bg-gray-100 text-gray-800' };
    if (value === 'RESERVED') return { ...badge, value, icon: ClockIcon, marker: 'fs-reserved-marker' };
    if (value === 'AVAILABLE') return { ...badge, value, icon: CheckIcon, marker: 'bg-green-500' };
    return { ...badge, value, icon: XMarkIcon, marker: 'bg-red-500' };
}

const getDefaultProductFormData = (): ProductFormData => ({
    name: '',
    description: '',
    originalPrice: 0,
    discountPercentage: 0,
    stockQuantity: 1,
    storeId: null,
    categoryId: null,
    galleryImages: [],
    expiryDate: '',
    status: 'AVAILABLE',
    active: true,
});

const calculateDiscountedPrice = (originalPrice: number, discountPercentage: number) => {
    const discount = Math.min(Math.max(Number(discountPercentage) || 0, 0), 100);
    return Math.round((Number(originalPrice) || 0) * (1 - discount / 100) * 100) / 100;
};

const IMAGE_SECTIONS: Array<{
    type: ProductImageType;
    title: string;
    description: string;
}> = [
    { type: 'COVER', title: 'Обложка бокса', description: 'Первое фото показывается в каталоге и будет главным.' },
    { type: 'INSIDE', title: 'Что внутри', description: 'Покажите состав бокса крупным планом.' },
    { type: 'OUTSIDE', title: 'Как выглядит снаружи', description: 'Добавьте упаковку и общий вид бокса.' },
];

// Old products only have a plain photo list: keep every photo as a cover until a manager moves it.
const legacyGalleryImages = (images: string[] = []): ProductGalleryImage[] =>
    Array.from(new Set(images.filter(Boolean))).map(url => ({ url, type: 'COVER' as const }));

const formatExpiryDateForApi = (date: string) => {
    if (!date) return undefined;

    const expiryDate = new Date(`${date}T23:59:59.999`);
    return Number.isNaN(expiryDate.getTime()) ? undefined : expiryDate.toISOString();
};

export default function ProductsPage() {
    const [mounted, setMounted] = useState(false);
    const [products, setProducts] = useState<ProductDTO[]>([]);
    const [stores, setStores] = useState<StoreDTO[]>([]);
    const [categories, setCategories] = useState<CategoryDTO[]>([]);
    const [stats, setStats] = useState<ProductStats | null>(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [searchQuery, setSearchQuery] = useState('');
    const [filterStore, setFilterStore] = useState<string>('all');
    const [filterCategory, setFilterCategory] = useState<string>('all');
    const [filterStatus, setFilterStatus] = useState<string>('all');
    const [currentPage, setCurrentPage] = useState(0);
    const [totalPages, setTotalPages] = useState(0);
    const productsRequest = useRef(0);
    const [errors, setErrors] = useState<ValidationError[]>([]);

    const { isOpen, openModal, closeModal } = useModal();
    const [selectedProduct, setSelectedProduct] = useState<ProductDTO | undefined>();

    const [formData, setFormData] = useState<ProductFormData>(getDefaultProductFormData);

    const fetchStats = async () => {
        try {
            setStats(await ProductService.getProductStats());
        } catch (error) {
            console.error('Failed to load product stats:', error);
            setStats(null);
        }
    };

    const fetchProducts = async () => {
        const request = ++productsRequest.current;
        try {
            setLoading(true);
            const response = await ProductService.filterProducts({
                query: searchQuery, store: filterStore, category: filterCategory, status: filterStatus,
            }, currentPage);
            if (request !== productsRequest.current) return;
            if (currentPage > 0 && currentPage >= response.totalPages) {
                setCurrentPage(Math.max(0, response.totalPages - 1));
                return;
            }
            setProducts(response.content);
            setTotalPages(response.totalPages);
            await fetchStats();
        } catch (error) {
            if (request !== productsRequest.current) return;
            setProducts([]);
            setTotalPages(0);
            console.error('Failed to fetch products:', error);
            toast.error('Не удалось загрузить товары');
        } finally {
            if (request === productsRequest.current) setLoading(false);
        }
    };

    const fetchStores = async () => {
        try {
            // Сначала пробуем получить активные магазины (без пагинации, полный список)
            try {
                const activeResponse = await storeApi.getActive();
                if (Array.isArray(activeResponse)) {
                    setStores(activeResponse as StoreDTO[]);
                    console.log('Stores set (active):', activeResponse);
                    return;
                }
            } catch (activeError) {
                console.warn('Failed to fetch active stores, falling back to getAll:', activeError);
            }

            const response = await storeApi.getAll();
            console.log('Stores response:', response);
            if (response && typeof response === 'object' && 'content' in response) {
                const pageableResponse = response as PageableResponse<StoreDTO>;
                setStores(pageableResponse.content);
                console.log('Stores set:', pageableResponse.content);
            } else if (Array.isArray(response)) {
                setStores(response as StoreDTO[]);
                console.log('Stores set (array):', response);
            }
        } catch (error) {
            console.error('Failed to fetch stores:', error);
            toast.error('Не удалось загрузить заведения');
        }
    };

    const fetchCategories = async () => {
        try {
            const response = await categoryApi.fetchCategories();
            console.log('Categories response:', response);
            setCategories(response);
        } catch (error) {
            console.error('Failed to fetch categories:', error);
            toast.error('Не удалось загрузить категории');
        }
    };

    useEffect(() => {
        setMounted(true);
        fetchStores();
        fetchCategories();
    }, []); // Загружаем stores и categories только 1 раз

    useEffect(() => {
        if (!mounted) return;
        const timer = setTimeout(() => { void fetchProducts(); }, searchQuery.trim() ? 250 : 0);
        const onReturn = () => {
            if (document.visibilityState === 'visible') void fetchProducts();
        };
        document.addEventListener('visibilitychange', onReturn);
        return () => {
            clearTimeout(timer);
            document.removeEventListener('visibilitychange', onReturn);
            productsRequest.current += 1;
        };
    }, [currentPage, filterStore, filterCategory, filterStatus, searchQuery, mounted]);

    useEffect(() => {
        // Clean up object URLs when component unmounts
        return () => {
            formData.galleryImages.forEach(image => {
                if (image.url.startsWith('blob:')) {
                    URL.revokeObjectURL(image.url);
                }
            });
        };
    }, []); // eslint-disable-line react-hooks/exhaustive-deps

    // Don't render anything until mounted
    if (!mounted) {
        return null;
    }

    const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        const { name, value, type } = e.target;
        setFormData(prev => {
            const nextValue = type === 'number' ? Number(value) : value;
            const nextFormData = {
                ...prev,
                [name]: nextValue
            };

            if (name === 'stockQuantity' && (prev.status === 'AVAILABLE' || prev.status === 'OUT_OF_STOCK')) {
                const stockQuantity = Number(nextValue) || 0;
                nextFormData.status = stockQuantity > 0 ? 'AVAILABLE' : 'OUT_OF_STOCK';
                nextFormData.active = stockQuantity > 0;
            }

            return nextFormData;
        });
        setErrors(prev => prev.filter(error => error.field !== name));
    };

    const handleSelectChange = (name: string, value: string) => {
        console.log('Select change:', { name, value });
        console.log('Current form data:', formData);

        if (name === 'categoryId') {
            const categoryId = value === '' ? null : Number(value);
            const selectedCategory = categories.find(cat => cat.id === categoryId);
            console.log('Selected category:', selectedCategory);
        }

        setFormData(prev => {
            if (name === 'storeId' || name === 'categoryId') {
                const newValue = value === '' ? null : Number(value);
                console.log(`Setting ${name} to:`, newValue);
                return {
                    ...prev,
                    [name]: newValue
                };
            }
            return {
                ...prev,
                [name]: value
            };
        });
    };

    const handleImageFilesChange = (type: ProductImageType, files: FileList | null) => {
        const selectedFiles = Array.from(files || []).filter(file => validateImageFile(file));
        if (selectedFiles.length === 0) return;

        setFormData(prev => {
            const availableSlots = Math.max(0, 15 - prev.galleryImages.length);
            const filesToAdd = selectedFiles.slice(0, availableSlots);
            if (filesToAdd.length < selectedFiles.length) {
                toast.error('Для одного бокса можно добавить не более 15 фотографий');
            }

            return {
                ...prev,
                galleryImages: [
                    ...prev.galleryImages,
                    ...filesToAdd.map(file => ({
                        type,
                        file,
                        url: URL.createObjectURL(file),
                    })),
                ],
            };
        });
    };

    const removeGalleryImage = (imageToRemove: ProductGalleryImage & { file?: File }) => {
        setFormData(prev => {
            if (imageToRemove.url.startsWith('blob:')) {
                URL.revokeObjectURL(imageToRemove.url);
            }

            return {
                ...prev,
                galleryImages: prev.galleryImages.filter(image => image !== imageToRemove),
            };
        });
    };

    const moveGalleryImage = (imageToMove: ProductGalleryImage & { file?: File }, type: ProductGalleryImage['type']) => {
        setFormData(prev => ({
            ...prev,
            galleryImages: [
                ...prev.galleryImages.filter(image => image !== imageToMove),
                { ...imageToMove, type },
            ],
        }));
    };

    const makePrimaryCover = (imageToPromote: ProductGalleryImage & { file?: File }) => {
        setFormData(prev => ({
            ...prev,
            galleryImages: [
                imageToPromote,
                ...prev.galleryImages.filter(image => image !== imageToPromote),
            ],
        }));
    };

    const validateForm = (): boolean => {
        const validationErrors: ValidationError[] = [];

        if (!formData.name.trim()) {
            validationErrors.push({ field: 'name', message: 'Название товара обязательно' });
        } else if (formData.name.length < 3 || formData.name.length > 100) {
            validationErrors.push({ field: 'name', message: 'Название товара должно содержать от 3 до 100 символов' });
        }

        if (formData.description && formData.description.length > 1000) {
            validationErrors.push({ field: 'description', message: 'Описание не может превышать 1000 символов' });
        }

        if (formData.originalPrice <= 0) {
            validationErrors.push({ field: 'originalPrice', message: 'Оригинальная цена должна быть больше 0' });
        }

        if (formData.stockQuantity < 0) {
            validationErrors.push({ field: 'stockQuantity', message: 'Количество на складе не может быть отрицательным' });
        }

        if (!formData.storeId) {
            validationErrors.push({ field: 'storeId', message: 'Заведение обязательно' });
        }

        if (!formData.categoryId) {
            validationErrors.push({ field: 'categoryId', message: 'Категория обязательна' });
        }

        if (formData.discountPercentage && (formData.discountPercentage < 0 || formData.discountPercentage > 100)) {
            validationErrors.push({ field: 'discountPercentage', message: 'Процент скидки должен быть от 0 до 100' });
        }

        setErrors(validationErrors);
        return validationErrors.length === 0;
    };

    const getFieldError = (fieldName: string): string | undefined => {
        return errors.find(error => error.field === fieldName)?.message;
    };

    const resetForm = () => {
        // Clean up object URLs to prevent memory leaks
        formData.galleryImages.forEach(image => {
            if (image.url.startsWith('blob:')) {
                URL.revokeObjectURL(image.url);
            }
        });
        
        setFormData(getDefaultProductFormData());
        setErrors([]);
        setSelectedProduct(undefined);
    };

    const handleCreate = () => {
        resetForm();
        openModal();
    };

    const handleEdit = (product: ProductDTO) => {
        setSelectedProduct(product);
        setFormData({
            name: product.name,
            description: product.description || '',
            originalPrice: Number(product.originalPrice) || 0,
            discountPercentage: product.discountPercentage || 0,
            stockQuantity: product.stockQuantity,
            storeId: product.storeId,
            categoryId: product.categoryId,
            galleryImages: product.galleryImages && product.galleryImages.length > 0
                ? product.galleryImages
                : legacyGalleryImages(product.images),
            expiryDate: product.expiryDate ? product.expiryDate.split('T')[0] : '',
            status: PRODUCT_STATUSES.some((status) => status.value === product.status) ? product.status : 'AVAILABLE',
            active: product.active !== false,
        });
        setErrors([]);
        openModal();
    };

    const handleCopyDeeplink = async (product: ProductDTO) => {
        try {
            const url = await communicationsApi.getDeeplink(`box_${product.id}`);
            await navigator.clipboard.writeText(url);
            toast.success(`Deeplink для "${product.name}" скопирован`);
        } catch (error) {
            console.error('Failed to copy product deeplink:', error);
            toast.error('Не удалось скопировать deeplink');
        }
    };

    const uploadGalleryImages = async (): Promise<ProductGalleryImage[]> => {
        const imagesBySection = IMAGE_SECTIONS.flatMap(section =>
            formData.galleryImages.filter(image => image.type === section.type)
        );

        const uploaded = await Promise.all(imagesBySection.map(async image => {
            if (!image.file) {
                return { url: image.url, type: image.type };
            }

            const validationError = FileUploadService.validateImageFile(image.file);
            if (validationError) {
                throw new Error(`${image.file.name}: ${validationError}`);
            }

            const uploadResponse = await FileUploadService.uploadImage(image.file);
            return { url: uploadResponse.url, type: image.type };
        }));
        // The same file uploaded twice comes back with the same URL: keep it once.
        const seen = new Set<string>();
        return uploaded.filter(image => !seen.has(image.url) && Boolean(seen.add(image.url)));
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();

        if (!validateForm()) {
            toast.error('Пожалуйста, исправьте ошибки валидации');
            return;
        }

        setSaving(true);
        try {
            // Find the selected category
            const selectedCategory = categories.find(cat => cat.id === formData.categoryId);
            if (!selectedCategory) {
                toast.error('Пожалуйста, выберите действительную категорию');
                return;
            }

            const galleryImages = await uploadGalleryImages();
            const imageUrls = galleryImages.map(image => image.url);

            // Format the expiry date to include time if it exists
            // Convert null values to undefined for API compatibility
            const price = calculateDiscountedPrice(formData.originalPrice, formData.discountPercentage);
            const formattedData: ProductUpdateRequest = {
                name: formData.name,
                description: formData.description,
                price,
                originalPrice: formData.originalPrice,
                discountPercentage: formData.discountPercentage,
                stockQuantity: formData.stockQuantity,
                storeId: formData.storeId ?? undefined,
                categoryId: formData.categoryId ?? undefined,
                images: imageUrls,
                galleryImages,
                expiryDate: formatExpiryDateForApi(formData.expiryDate),
                status: formData.status,
                active: formData.active,
            };

            if (selectedProduct) {
                const requestedStoreId = formData.storeId as number;
                const updatedProduct = await ProductService.updateProduct(selectedProduct.id, formattedData);

                if (Number(updatedProduct.storeId) !== requestedStoreId) {
                    throw new Error('Сервер не сохранил выбранное заведение');
                }

                const selectedStore = stores.find(store => store.id === requestedStoreId);
                const productWithCurrentStore = {
                    ...updatedProduct,
                    storeId: requestedStoreId,
                    storeName: updatedProduct.storeName || selectedStore?.name,
                    storeAddress: updatedProduct.storeAddress || selectedStore?.address,
                };

                setProducts(currentProducts => currentProducts.map(product =>
                    product.id === updatedProduct.id ? productWithCurrentStore : product
                ));
                await fetchStats();
                toast.success('Товар успешно обновлен');
            } else {
                // For create, we need ProductCreateRequest
                const createData: ProductCreateRequest = {
                    name: formData.name,
                    description: formData.description,
                    price,
                    originalPrice: formData.originalPrice,
                    discountPercentage: formData.discountPercentage,
                    stockQuantity: formData.stockQuantity,
                    storeId: formData.storeId ?? undefined,
                    categoryId: formData.categoryId ?? undefined,
                    images: imageUrls,
                    galleryImages,
                    expiryDate: formatExpiryDateForApi(formData.expiryDate),
                    status: formData.status,
                    active: formData.active,
                };
                await ProductService.createProduct(createData);
                await fetchProducts();
                toast.success('Товар успешно создан');
            }

            closeModal();
            resetForm();
        } catch (error: any) {
            console.error('Error saving product:', error);
            if (error.response?.data?.message) {
                toast.error(`Ошибка: ${error.response.data.message}`);
            } else if (error instanceof Error && error.message) {
                toast.error(error.message);
            } else {
                toast.error('Не удалось сохранить товар');
            }
        } finally {
            setSaving(false);
        }
    };

    const handleDelete = async (id: number) => {
        if (!confirm('Вы уверены, что хотите удалить этот товар?')) {
            return;
        }

        try {
            await ProductService.deleteProduct(id);
            toast.success('Товар успешно удален');
            await fetchProducts();
        } catch (error) {
            console.error('Error deleting product:', error);
            toast.error('Не удалось удалить товар. Обновите страницу и войдите снова, если сессия истекла.');
        }
    };

    const filteredProducts = products;

    const formatDate = (dateString?: string) => {
        if (!dateString) return 'N/A';
        try {
            return new Intl.DateTimeFormat('ru-RU', {
                year: 'numeric',
                month: 'short',
                day: 'numeric',
                hour: '2-digit',
                minute: '2-digit'
            }).format(new Date(dateString));
        } catch (error) {
            console.error('Error formatting date:', error);
            return 'Неверная дата';
        }
    };

    const StatsCards = () => {
        return (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4 mb-6">
                <Card>
                    <CardContent className="p-6">
                        <div className="flex items-center">
                            <div className="flex-1">
                                <p className="text-sm font-medium text-gray-600">Всего товаров</p>
                                <p className="text-2xl font-bold text-gray-900">
                                    {stats?.totalProducts ?? '—'}
                                </p>
                            </div>
                            <div className="p-3 bg-blue-100 rounded-full">
                                <svg className="w-6 h-6 text-blue-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4" />
                                </svg>
                            </div>
                        </div>
                    </CardContent>
                </Card>

                <Card>
                    <CardContent className="p-6">
                        <div className="flex items-center">
                            <div className="flex-1">
                                <p className="text-sm font-medium text-gray-600">Активные товары</p>
                                <p className="text-2xl font-bold text-green-600">
                                    {stats?.activeProducts ?? '—'}
                                </p>
                            </div>
                            <div className="p-3 bg-green-100 rounded-full">
                                <svg className="w-6 h-6 text-green-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                                </svg>
                            </div>
                        </div>
                    </CardContent>
                </Card>

                <Card>
                    <CardContent className="p-6">
                        <div className="flex items-center">
                            <div className="flex-1">
                                <p className="text-sm font-medium text-gray-600">Нет в наличии</p>
                                <p className="text-2xl font-bold text-red-600">
                                    {stats?.outOfStockProducts ?? '—'}
                                </p>
                            </div>
                            <div className="p-3 bg-red-100 rounded-full">
                                <svg className="w-6 h-6 text-red-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-2.5L13.732 4c-.77-.833-1.732-.833-2.5 0L5.314 18.5c-.77.833.192 2.5 1.732 2.5z" />
                                </svg>
                            </div>
                        </div>
                    </CardContent>
                </Card>

                <Card>
                    <CardContent className="p-6">
                        <div className="flex items-center">
                            <div className="flex-1" style={{ minWidth: 0 }}>
                                <p className="text-sm font-medium text-gray-600">Стоимость доступных остатков</p>
                                <p className="text-2xl font-bold text-purple-600" style={{ overflowWrap: 'anywhere', fontSize: 'clamp(14px, 1.2vw, 20px)' }}>
                                    {stats ? formatCurrency(stats.totalValue) : '—'}
                                </p>
                            </div>
                            <div className="p-3 bg-purple-100 rounded-full">
                                <svg className="w-6 h-6 text-purple-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1" />
                                </svg>
                            </div>
                        </div>
                    </CardContent>
                </Card>
            </div>
        );
    };

    return (
        <ProtectedRoute allowedRoles={['SUPER_ADMIN', 'STORE_MANAGER', 'STORE_OWNER']}>
            <div className="p-6">
                <div className="mb-8">
                    <h1 className="text-3xl font-bold text-gray-900 mb-2">Управление товарами</h1>
                    <p className="text-gray-600">Управляйте своими товарами, запасами и ценами</p>
                </div>

                <StatsCards />

                {/* Filters and Search */}
                <Card className="mb-6">
                    <CardContent className="p-6">
                        <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
                            <div className="md:col-span-2">
                                <Input
                                    type="text"
                                    placeholder="Поиск товаров..."
                                    value={searchQuery}
                                    onChange={(e) => { setCurrentPage(0); setSearchQuery(e.target.value); }}
                                    className="w-full"
                                />
                            </div>

                            <select
                                value={filterStore}
                                onChange={(e) => { setCurrentPage(0); setFilterStore(e.target.value); }}
                                className="w-full h-10 px-3 rounded-md border border-gray-300 bg-white dark:bg-gray-800 dark:border-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                            >
                                <option value="all">Все заведения</option>
                                {stores.map((store) => (
                                    <option key={store.id} value={store.id.toString()}>
                                        {store.name}
                                    </option>
                                ))}
                            </select>

                            <select
                                value={filterCategory}
                                onChange={(e) => { setCurrentPage(0); setFilterCategory(e.target.value); }}
                                className="w-full h-10 px-3 rounded-md border border-gray-300 bg-white dark:bg-gray-800 dark:border-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                            >
                                <option value="all">Все категории</option>
                                {categories.map((category) => (
                                    <option key={category.id} value={category.id.toString()}>
                                        {category.name}
                                    </option>
                                ))}
                            </select>

                            <select
                                value={filterStatus}
                                onChange={(e) => { setCurrentPage(0); setFilterStatus(e.target.value); }}
                                className="w-full h-10 px-3 rounded-md border border-gray-300 bg-white dark:bg-gray-800 dark:border-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500 text-sm"
                            >
                                <option value="all">Все статусы</option>
                                {DISPLAY_STATUSES.map((status) => (
                                    <option key={status.value} value={status.value}>
                                        {status.label}
                                    </option>
                                ))}
                            </select>
                        </div>

                        <div className="mt-4 flex justify-end">
                            <Button onClick={handleCreate} className="bg-blue-600 hover:bg-blue-700">
                                Добавить новый товар
                            </Button>
                        </div>
                    </CardContent>
                </Card>

                {/* Products Table */}
                <Card>
                    <CardContent className="p-0">
                        {loading ? (
                            <div className="p-6">
                                <div className="space-y-4">
                                    {[...Array(5)].map((_, i) => (
                                        <Skeleton key={i} className="h-16 w-full" />
                                    ))}
                                </div>
                            </div>
                        ) : (
                            <Table>
                                <TableHeader>
                                    <TableRow>
                                        <TableHead>Товар</TableHead>
                                        <TableHead>Заведение</TableHead>
                                        <TableHead>Категория</TableHead>
                                        <TableHead>Цена</TableHead>
                                        <TableHead>Запас</TableHead>
                                        <TableHead>Статус</TableHead>
                                        <TableHead>Создан</TableHead>
                                        <TableHead className="text-right">Действия</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {filteredProducts.length === 0 ? (
                                        <TableRow>
                                            <TableCell colSpan={8} className="text-center py-8">
                                                <div className="text-gray-500">
                                                    <p className="text-lg font-medium">Товары не найдены</p>
                                                    <p className="text-sm">Создайте свой первый товар, чтобы начать</p>
                                                </div>
                                            </TableCell>
                                        </TableRow>
                                    ) : (
                                        filteredProducts.map((product) => {
                                            const status = productStatusView(product);
                                            return <TableRow key={product.id}>
                                                <TableCell>
                                                    <div className="flex items-center space-x-3">
                                                        <div className="relative w-10 h-10 flex-shrink-0">
                                                            {product.images && product.images[0] ? (
                                                                <img
                                                                    src={product.images[0]}
                                                                    alt={product.name}
                                                                    className="w-10 h-10 rounded-lg object-cover"
                                                                />
                                                            ) : (
                                                                <div className="w-10 h-10 bg-gray-200 rounded-lg flex items-center justify-center">
                                                                    <svg className="w-6 h-6 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                                                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
                                                                    </svg>
                                                                </div>
                                                            )}
                                                            <span
                                                                title={status.label}
                                                                className={`absolute -top-1.5 -left-1.5 w-5 h-5 rounded-full flex items-center justify-center border-2 border-white shadow ${status.marker}`}
                                                            >
                                                                <status.icon className="w-3 h-3 text-white" strokeWidth={3} aria-hidden="true" />
                                                            </span>
                                                        </div>
                                                        <div>
                                                            <p className="font-medium text-gray-900">{product.name}</p>
                                                            <p className="text-sm text-gray-500 truncate max-w-[200px]">
                                                                {product.description || 'Нет описания'}
                                                            </p>
                                                        </div>
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <div>
                                                        <p className="font-medium">{product.storeName || `Store ${product.storeId}`}</p>
                                                        {product.storeAddress && (
                                                            <p className="text-sm text-gray-500 truncate max-w-[150px]">
                                                                {product.storeAddress}
                                                            </p>
                                                        )}
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <Badge variant="outline">
                                                        {product.categoryName || `Category ${product.categoryId}`}
                                                    </Badge>
                                                </TableCell>
                                                <TableCell>
                                                    <div>                                    <p className="font-medium">{formatCurrency(Number(product.price))}</p>
                                                        {product.originalPrice && Number(product.originalPrice) > Number(product.price) && (
                                                            <p className="text-sm text-gray-500 line-through">
                                                                {formatCurrency(Number(product.originalPrice))}
                                                            </p>
                                                        )}
                                                        {product.discountPercentage && product.discountPercentage > 0 && (
                                                            <p className="text-sm text-green-600">
                                                                -{product.discountPercentage}%
                                                            </p>
                                                        )}
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <div>
                                                        <p className={`font-medium ${product.stockQuantity === 0 ? 'text-red-600' : product.stockQuantity < 10 ? 'text-yellow-600' : 'text-green-600'}`}>
                                                            {product.stockQuantity}
                                                        </p>
                                                        {product.stockQuantity < 10 && product.stockQuantity > 0 && (
                                                            <p className="text-xs text-yellow-600">Мало на складе</p>
                                                        )}
                                                    </div>
                                                </TableCell>
                                                <TableCell>
                                                    <Badge variant={status.value === 'RESERVED' ? "outline" : "default"} className={`${status.color} gap-1 border-0`}>
                                                        {status.value === 'RESERVED' && <ClockIcon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                                                        {status.label}
                                                    </Badge>
                                                </TableCell>
                                                <TableCell>
                                                    <p className="text-sm text-gray-600">
                                                        {formatDate(product.createdAt)}
                                                    </p>
                                                </TableCell>
                                                <TableCell className="text-right">
                                                    <div className="flex items-center justify-end space-x-2">
                                                        <Button
                                                            variant="outline"
                                                            size="sm"
                                                            onClick={() => handleCopyDeeplink(product)}
                                                            title="Скопировать deeplink"
                                                            aria-label={`Скопировать deeplink для ${product.name}`}
                                                        >
                                                            <ClipboardDocumentIcon className="h-4 w-4" />
                                                        </Button>
                                                        <Button
                                                            variant="outline"
                                                            size="sm"
                                                            onClick={() => handleEdit(product)}
                                                        >
                                                            Редактировать
                                                        </Button>
                                                        <Button
                                                            variant="outline"
                                                            size="sm"
                                                            onClick={() => handleDelete(product.id)}
                                                            className="text-red-600 hover:text-red-700 hover:bg-red-50"
                                                        >
                                                            Удалить
                                                        </Button>
                                                    </div>
                                                </TableCell>
                                            </TableRow>;
                                        })
                                    )}
                                </TableBody>
                            </Table>
                        )}

                        {/* Pagination */}
                        {totalPages > 1 && (
                            <div className="flex items-center justify-between px-6 py-4 border-t">
                                <div className="text-sm text-gray-500">
                                    Страница {currentPage + 1} из {totalPages}
                                </div>
                                <div className="flex items-center space-x-2">
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        disabled={currentPage === 0}
                                        onClick={() => setCurrentPage(prev => prev - 1)}
                                    >
                                        Назад
                                    </Button>
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        disabled={currentPage >= totalPages - 1}
                                        onClick={() => setCurrentPage(prev => prev + 1)}
                                    >
                                        Вперед
                                    </Button>
                                </div>
                            </div>
                        )}
                    </CardContent>
                </Card>

                {/* Product Form Modal */}
                <Modal
                    isOpen={isOpen}
                    onClose={closeModal}
                    className="max-w-4xl"
                >
                    <div
                        className="bg-white dark:bg-gray-900 rounded-lg p-6 max-h-[90vh] overflow-y-auto relative"
                        style={{ zIndex: 9999 }}
                    >
                        <div className="mb-6">
                            <h2 className="text-2xl font-bold text-gray-900 dark:text-white">
                                {selectedProduct ? 'Редактировать товар' : 'Создать новый товар'}
                            </h2>
                            <p className="text-gray-600 dark:text-gray-400">
                                {selectedProduct ? 'Обновить информацию о товаре' : 'Добавить новый товар в инвентарь'}
                            </p>
                            {/* Debug info */}
                            {process.env.NODE_ENV === 'development' && (
                                <div className="mt-2 text-xs text-gray-500">
                                    Debug: Stores: {stores.length}, Categories: {categories.length},
                                    StoreId: {formData.storeId}, CategoryId: {formData.categoryId}
                                </div>
                            )}
                        </div>

                        <form onSubmit={handleSubmit} className="space-y-6">
                            {/* Basic Information */}
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                <div>
                                    <Label htmlFor="name">Название товара *</Label>
                                    <Input
                                        id="name"
                                        name="name"
                                        type="text"
                                        value={formData.name}
                                        onChange={handleInputChange}
                                        placeholder="Введите название товара"
                                        className={getFieldError('name') ? 'border-red-500' : ''}
                                    />
                                    {getFieldError('name') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('name')}</p>
                                    )}
                                </div>

                                <div>
                                    <Label htmlFor="storeId">Заведение *</Label>
                                    <select
                                        id="storeId"
                                        name="storeId"
                                        value={formData.storeId?.toString() || ''}
                                        onChange={(e) => handleSelectChange('storeId', e.target.value)}
                                        className={`flex h-10 w-full rounded-md border bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 ${getFieldError('storeId') ? 'border-red-500' : 'border-input'}`}
                                    >
                                        <option value="">{stores.length > 0 ? "Выберите заведение" : "Нет доступных заведений"}</option>
                                        {stores.map((store) => (
                                            <option key={store.id} value={store.id.toString()}>
                                                {store.name}
                                            </option>
                                        ))}
                                    </select>
                                    {getFieldError('storeId') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('storeId')}</p>
                                    )}
                                </div>
                            </div>

                            <div>
                                <Label htmlFor="description">Описание</Label>
                                <Textarea
                                    id="description"
                                    name="description"
                                    value={formData.description}
                                    onChange={handleInputChange}
                                    placeholder="Введите описание товара"
                                    rows={3}
                                    className={getFieldError('description') ? 'border-red-500' : ''}
                                />
                                {getFieldError('description') && (
                                    <p className="mt-1 text-sm text-red-500">{getFieldError('description')}</p>
                                )}
                            </div>

                            {/* Price and Category */}
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                                <div>
                                    <Label htmlFor="originalPrice">Оригинальная цена *</Label>
                                    <Input
                                        id="originalPrice"
                                        name="originalPrice"
                                        type="number"
                                        step="0.01"
                                        min="0"
                                        value={formData.originalPrice}
                                        onChange={handleInputChange}
                                        placeholder="0.00"
                                        className={getFieldError('originalPrice') ? 'border-red-500' : ''}
                                    />
                                    {getFieldError('originalPrice') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('originalPrice')}</p>
                                    )}
                                </div>

                                <div>
                                    <Label htmlFor="discountPercentage">Скидка %</Label>
                                    <Input
                                        id="discountPercentage"
                                        name="discountPercentage"
                                        type="number"
                                        step="0.01"
                                        min="0"
                                        max="100"
                                        value={formData.discountPercentage}
                                        onChange={handleInputChange}
                                        placeholder="0"
                                        className={getFieldError('discountPercentage') ? 'border-red-500' : ''}
                                    />
                                    {getFieldError('discountPercentage') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('discountPercentage')}</p>
                                    )}
                                </div>

                                <div>
                                    <Label htmlFor="calculatedPrice">Цена со скидкой (авто)</Label>
                                    <Input
                                        id="calculatedPrice"
                                        name="calculatedPrice"
                                        type="text"
                                        value={calculateDiscountedPrice(formData.originalPrice, formData.discountPercentage).toFixed(2)}
                                        readOnly
                                        disabled
                                        className="bg-gray-100 dark:bg-gray-800 cursor-not-allowed"
                                    />
                                    <p className="mt-1 text-xs text-gray-500">Автоматически рассчитывается</p>
                                </div>
                            </div>

                            {/* Stock and Category */}
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                                <div>
                                    <Label htmlFor="stockQuantity">Количество на складе *</Label>
                                    <Input
                                        id="stockQuantity"
                                        name="stockQuantity"
                                        type="number"
                                        min="0"
                                        value={formData.stockQuantity}
                                        onChange={handleInputChange}
                                        placeholder="0"
                                        className={getFieldError('stockQuantity') ? 'border-red-500' : ''}
                                    />
                                    {getFieldError('stockQuantity') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('stockQuantity')}</p>
                                    )}
                                </div>

                                <div>
                                    <Label htmlFor="categoryId">Категория *</Label>
                                    <select
                                        id="categoryId"
                                        name="categoryId"
                                        value={formData.categoryId?.toString() || ''}
                                        onChange={(e) => handleSelectChange('categoryId', e.target.value)}
                                        className={`flex h-10 w-full rounded-md border bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 ${getFieldError('categoryId') ? 'border-red-500' : 'border-input'}`}
                                    >
                                        <option value="">{categories.length > 0 ? "Выберите категорию" : "Нет доступных категорий"}</option>
                                        {categories.map((category) => (
                                            <option key={category.id} value={category.id.toString()}>
                                                {category.name}
                                            </option>
                                        ))}
                                    </select>
                                    {getFieldError('categoryId') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('categoryId')}</p>
                                    )}
                                </div>

                                <div>
                                    <Label htmlFor="status">Статус *</Label>
                                    <select
                                        id="status"
                                        name="status"
                                        value={formData.status}
                                        onChange={(e) => handleSelectChange('status', e.target.value)}
                                        className={`flex h-10 w-full rounded-md border bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 ${getFieldError('status') ? 'border-red-500' : 'border-input'}`}
                                    >
                                        {PRODUCT_STATUSES.map((status) => (
                                            <option key={status.value} value={status.value}>
                                                {status.label}
                                            </option>
                                        ))}
                                    </select>
                                    {getFieldError('status') && (
                                        <p className="mt-1 text-sm text-red-500">{getFieldError('status')}</p>
                                    )}
                                </div>
                            </div>

                            {/* Expiry Date */}
                            <div>
                                <Label htmlFor="expiryDate">Срок годности</Label>
                                <Input
                                    id="expiryDate"
                                    name="expiryDate"
                                    type="date"
                                    value={formData.expiryDate}
                                    onChange={handleInputChange}
                                />
                            </div>

                            {/* Images */}
                            <div>
                                <Label>Фотографии бокса</Label>
                                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                                    Добавьте обложки, фотографии содержимого и упаковки. Можно выбрать несколько файлов сразу — до 15 фото на один бокс.
                                </p>
                                <div className="mt-4 space-y-4">
                                    {IMAGE_SECTIONS.map(section => {
                                        const sectionImages = formData.galleryImages.filter(image => image.type === section.type);
                                        const primaryCover = formData.galleryImages.find(image => image.type === 'COVER');

                                        return (
                                            <div key={section.type} className="rounded-2xl border border-gray-200 bg-gray-50/70 p-4 dark:border-gray-800 dark:bg-gray-900/40">
                                                <div className="flex items-start justify-between gap-3">
                                                    <div>
                                                        <p className="font-semibold text-gray-900 dark:text-white">{section.title}</p>
                                                        <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">{section.description}</p>
                                                    </div>
                                                    <span className="shrink-0 rounded-full bg-white px-2.5 py-1 text-xs font-medium text-gray-600 shadow-sm dark:bg-gray-800 dark:text-gray-300">
                                                        {sectionImages.length} фото
                                                    </span>
                                                </div>

                                                {sectionImages.length > 0 && (
                                                    <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
                                                        {sectionImages.map((image, index) => {
                                                            const isPrimary = section.type === 'COVER' && image === primaryCover;
                                                            return (
                                                                <div key={`${image.url}-${index}`} className="group relative aspect-square overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
                                                                    <img src={image.url} alt={`${section.title}, фото ${index + 1}`} className="h-full w-full object-cover" />
                                                                    <div className="absolute inset-x-0 bottom-0 flex items-end justify-between gap-2 bg-gradient-to-t from-black/75 via-black/25 to-transparent p-2 pt-8">
                                                                        <select
                                                                            aria-label="Раздел фото"
                                                                            value={image.type}
                                                                            onChange={event => moveGalleryImage(image, event.target.value as ProductGalleryImage['type'])}
                                                                            className="max-w-[60%] rounded-lg bg-white/90 px-1.5 py-1 text-[11px] font-semibold text-gray-800 shadow-sm"
                                                                        >
                                                                            <option value="COVER">{isPrimary ? 'Главная' : 'Обложка'}</option>
                                                                            <option value="INSIDE">Внутри</option>
                                                                            <option value="OUTSIDE">Снаружи</option>
                                                                        </select>
                                                                        <button
                                                                            type="button"
                                                                            onClick={() => removeGalleryImage(image)}
                                                                            className="rounded-lg bg-white/90 px-2 py-1 text-[11px] font-semibold text-red-600 shadow-sm transition hover:bg-white"
                                                                        >
                                                                            Удалить
                                                                        </button>
                                                                    </div>
                                                                    {section.type === 'COVER' && !isPrimary && (
                                                                        <button
                                                                            type="button"
                                                                            onClick={() => makePrimaryCover(image)}
                                                                            className="absolute left-2 top-2 rounded-full bg-black/60 px-2.5 py-1 text-[10px] font-semibold text-white backdrop-blur"
                                                                        >
                                                                            Сделать главной
                                                                        </button>
                                                                    )}
                                                                </div>
                                                            );
                                                        })}
                                                    </div>
                                                )}

                                                <label className="mt-3 flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-[#4CAD73]/50 bg-white px-4 py-3 text-sm font-semibold text-[#328a54] transition hover:border-[#4CAD73] hover:bg-[#F2FAF5] dark:bg-gray-900">
                                                    <PlusIcon className="h-4 w-4" />
                                                    Добавить фото
                                                    <input
                                                        type="file"
                                                        accept="image/jpeg,image/png,image/gif,image/webp"
                                                        multiple
                                                        className="sr-only"
                                                        onChange={(event) => {
                                                            handleImageFilesChange(section.type, event.target.files);
                                                            event.currentTarget.value = '';
                                                        }}
                                                    />
                                                </label>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>

                            {/* Active Toggle */}
                            <div className="rounded-xl border border-gray-200 bg-gray-50 p-4 dark:border-gray-800 dark:bg-gray-800/50">
                                <button
                                    type="button"
                                    aria-pressed={formData.active}
                                    onClick={() => setFormData(prev => ({ ...prev, active: !prev.active }))}
                                    className={`flex w-full items-center justify-between rounded-xl border px-4 py-3 text-left transition-colors ${
                                        formData.active
                                            ? 'border-green-200 bg-green-50 text-green-800'
                                            : 'border-gray-200 bg-white text-gray-600 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-300'
                                    }`}
                                >
                                    <span>
                                        <span className="block text-sm font-semibold">
                                            {formData.active ? 'Товар активен' : 'Товар скрыт'}
                                        </span>
                                        <span className="mt-0.5 block text-xs opacity-75">
                                            Активный товар будет виден покупателям в miniapp
                                        </span>
                                    </span>
                                    <span
                                        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 ${
                                            formData.active ? 'border-green-600 bg-green-600 text-white' : 'border-gray-300 bg-white'
                                        }`}
                                    >
                                        {formData.active ? '✓' : ''}
                                    </span>
                                </button>
                            </div>

                            {/* Validation Errors Summary */}
                            {errors.length > 0 && (
                                <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
                                    <p className="text-sm text-red-600 dark:text-red-400 font-medium mb-2">
                                        Пожалуйста, исправьте следующие ошибки:
                                    </p>
                                    <ul className="list-disc list-inside text-sm text-red-600 dark:text-red-400">
                                        {errors.map((error, index) => (
                                            <li key={index}>{error.message}</li>
                                        ))}
                                    </ul>
                                </div>
                            )}

                            {/* Form Actions */}
                            <div className="flex items-center justify-end space-x-4 pt-6">
                                <Button
                                    type="button"
                                    variant="outline"
                                    onClick={closeModal}
                                    disabled={saving}
                                >
                                    Отмена
                                </Button>
                                <Button
                                    type="submit"
                                    disabled={saving}
                                    className="bg-blue-600 hover:bg-blue-700"
                                >
                                    {saving ? 'Сохранение...' : selectedProduct ? 'Обновить товар' : 'Создать товар'}
                                </Button>
                            </div>
                        </form>
                    </div>
                </Modal>
            </div>
        </ProtectedRoute>
    );
}
