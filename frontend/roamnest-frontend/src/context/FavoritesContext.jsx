import { createContext, useState, useEffect } from 'react';
import { useAuth } from '../hooks/useAuth';
import { getFavorites, addFavorite, removeFavorite } from '../api/favorites';

export const FavoritesContext = createContext(null);

export const FavoritesProvider = ({ children }) => {
    const { user } = useAuth();
    const [favorites, setFavorites] = useState([]);
    const [loading, setLoading] = useState(false);

    const loadFavorites = async () => {
        if (!user) {
            setFavorites([]);
            return;
        }
        setLoading(true);
        try {
            const data = await getFavorites();
            const items = Array.isArray(data) ? data : data.results || [];
            setFavorites(items);
        } catch (err) {
            console.error('Помилка завантаження обраного:', err);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        loadFavorites();
    }, [user]);

    const isFavorite = (propertyId) => {
        if (!propertyId) return false;
        return favorites.some(fav => {
            const idToCheck = fav.property?.id || fav.property_id || fav.id;
            return Number(idToCheck) === Number(propertyId);
        });
    };

    const toggleFavorite = async (propertyId, propertyData = null) => {
        if (!user) return false;
        const currentlyFav = isFavorite(propertyId);

        // ОПТИМИСТИЧНОЕ ОБНОВЛЕНИЕ (мгновенно меняем UI)
        if (currentlyFav) {
            setFavorites(prev => prev.filter(fav => Number(fav.property?.id || fav.property_id || fav.id) !== Number(propertyId)));
        } else if (propertyData) {
            // Добавляем заглушку с реальными данными, чтобы сердечко сразу стало красным
            setFavorites(prev => [...prev, { id: Date.now(), property: propertyData }]);
        }

        try {
            if (currentlyFav) {
                await removeFavorite(propertyId);
            } else {
                await addFavorite(propertyId);
            }
            // Синхронизируем с сервером в фоне
            await loadFavorites(); 
            return true;
        } catch (err) {
            console.error('Помилка зміни обраного:', err);
            // Если ошибка — откатываем назад
            await loadFavorites(); 
            alert(`Помилка: ${err.response?.data?.detail || 'Не вдалося оновити список бажань.'}`);
            return false;
        }
    };

    return (
        <FavoritesContext.Provider value={{ favorites, isFavorite, toggleFavorite, loading }}>
            {children}
        </FavoritesContext.Provider>
    );
};