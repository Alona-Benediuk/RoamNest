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

// Спільне для обох кабінетів: профіль, основна картка, вихід
const useCabinetData = () => {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    const [profile, setProfile] = useState(null);
    const [card, setCard] = useState(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        if (!user) return;
        const load = async () => {
            try {
                setProfile(await getProfile());
                const cards = asList(await getPaymentMethods().catch(() => []));
                setCard(cards.find((c) => c.is_default) || cards[0] || null);
            } catch (err) {
                if (err.response?.status === 401) {
                    logout();
                    navigate('/register');
                }
            } finally {
                setLoading(false);
            }
        };
        load();
    }, [user, logout, navigate]);

    const handleLogout = () => {
        logout();
        navigate('/');
    };

    return { user, profile, setProfile, card, loading, handleLogout };
};

export default useCabinetData;