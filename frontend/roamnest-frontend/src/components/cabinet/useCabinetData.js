import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { getProfile } from '../../api/profile';
import { getPaymentMethods } from '../../api/cabinet';

export const asList = (data) => (Array.isArray(data) ? data : data?.results || []);

export const mainImage = (p) => {
    const imgs = p?.images || [];
    return (imgs.find((i) => i.is_main) || imgs[0])?.image_url || p?.main_image || '';
};

export const OWNER_CARDS_KEY = 'roamnest_owner_cards';

export const readOwnerCards = () => {
    try {
        const raw = localStorage.getItem(OWNER_CARDS_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
};

// Спільне для обох кабінетів: профіль, основна картка, вихід
const useCabinetData = () => {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    const [profile, setProfile] = useState(null);
    const [card, setCard] = useState(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        if (!user) {
            setLoading(false);
            return;
        }

        let cancelled = false;

        const load = async () => {
            setLoading(true);
            try {
                const profileData = await getProfile();
                if (cancelled) return;
                setProfile(profileData);

                const role = String(profileData?.role || user?.role || '').toUpperCase();

                if (role === 'USER') {
                    const cards = asList(await getPaymentMethods().catch(() => []));
                    if (!cancelled) {
                        setCard(
                            cards.find((c) => c.is_default || c.is_primary) ||
                            cards[0] ||
                            null
                        );
                    }
                } else {
                    // OWNER / ADMIN: /api/payment-methods/ даёт 403, поэтому только локальные
                    const ownerCards = readOwnerCards();
                    if (!cancelled) {
                        setCard(
                            ownerCards.find((c) => c.is_default || c.is_primary) ||
                            ownerCards[0] ||
                            null
                        );
                    }
                }
            } catch (err) {
                if (err?.response?.status === 401) {
                    logout();
                    navigate('/register');
                }
            } finally {
                if (!cancelled) setLoading(false);
            }
        };

        load();

        return () => {
            cancelled = true;
        };
    }, [user, logout, navigate]);

    const handleLogout = () => {
        logout();
        navigate('/');
    };

    return { user, profile, setProfile, card, loading, handleLogout };
};

export default useCabinetData;