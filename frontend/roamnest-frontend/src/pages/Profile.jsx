import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getMyBookings, cancelBooking } from '../api/bookings';
import { getPropertyById } from '../api/properties';
import { getFavorites } from '../api/cabinet';
import CabinetLayout from '../components/cabinet/CabinetLayout';
import CabinetSidebar from '../components/cabinet/CabinetSidebar';
import CabinetSection from '../components/cabinet/CabinetSection';
import ChatPreview from '../components/cabinet/ChatPreview';
import PropertyListItem from '../components/property/PropertyListItem';
import useCabinetData, { asList, mainImage } from '../components/cabinet/useCabinetData';

const ACTIVE = ['PENDING', 'CONFIRMED'];
const STATUS = { PENDING: 'Очікує підтвердження', CONFIRMED: 'Підтверджено', CANCELLED: 'Скасовано', COMPLETED: 'Завершено' };

const shortDate = (s) => (s ? s.split('-').reverse().slice(0, 2).join('.') : '');

// Кабінет гостя
const Profile = () => {
    const { user, profile, setProfile, card, loading, handleLogout } = useCabinetData();
    const [bookings, setBookings] = useState([]);
    const [places, setPlaces] = useState({});
    const [favorites, setFavorites] = useState([]);

    const [reload, setReload] = useState(0);

    useEffect(() => {
        if (!user) return;
        const load = async () => {
            const list = asList(await getMyBookings(user.id).catch(() => []));
            setBookings(list);

            // фото й місто житла для кожного бронювання
            const ids = [...new Set(list.map((b) => b.property_id).filter(Boolean))];
            const loaded = await Promise.all(ids.map((id) => getPropertyById(id).catch(() => null)));
            setPlaces(Object.fromEntries(loaded.filter(Boolean).map((p) => [p.id, p])));
        };
        load();
        getFavorites().then((d) => setFavorites(asList(d))).catch(() => {});
    }, [user, reload]);

    const handleCancel = async (id) => {
        if (!window.confirm('Скасувати це бронювання?')) return;
        try {
            await cancelBooking(id);
            setReload((r) => r + 1);
        } catch (err) {
            alert(err.response?.data?.detail || 'Не вдалося скасувати бронювання.');
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;
    if (!profile) return <div className="loader">Немає доступу до даних...</div>;

    const active = bookings.filter((b) => ACTIVE.includes(b.status));
    const history = bookings.filter((b) => !ACTIVE.includes(b.status));

    const bookingRow = (b, isHistory) => {
        const place = places[b.property_id];
        return (
            <article className="rn-cab-item" key={b.id}>
                <img className="rn-cab-item__img" src={mainImage(place)} alt="" />
                <div className="rn-cab-item__body">
                    <Link to={`/properties/${b.property_id}`} className="rn-cab-item__title">{b.property_title || place?.title}</Link>
                    <p className="rn-cab-item__meta">{[place?.city, place?.country].filter(Boolean).join(', ')}</p>
                    <p className="rn-cab-item__meta">{b.rental_unit_title}</p>
                    <span className="rn-cab-item__price">${Math.round(b.total_price || 0)}</span>

                    <div className="rn-cab-item__bottom">
                        {isHistory ? (
                            b.status === 'COMPLETED'
                                ? <Link to={`/properties/${b.property_id}`} className="rn-cab-item__action">Залишити відгук</Link>
                                : <span className="rn-cab-status">{STATUS[b.status] || b.status}</span>
                        ) : (
                            <button type="button" className="rn-cab-item__action rn-cab-item__action--outline" onClick={() => handleCancel(b.id)}>
                                Відмінити бронювання
                            </button>
                        )}
                        <span className={`rn-cab-dates ${isHistory ? 'rn-cab-dates--past' : ''}`}>
                            <span>{shortDate(b.check_in)}</span><i /><span>{shortDate(b.check_out)}</span>
                        </span>
                    </div>
                </div>
            </article>
        );
    };

    return (
        <CabinetLayout
            sidebar={
                <CabinetSidebar profile={profile} card={card} onProfileSaved={setProfile} onLogout={handleLogout}>
                    <Link to="/my-reviews" className="rn-cab-btn">Мої відгуки</Link>
                </CabinetSidebar>
            }
        >
            <CabinetSection title="Чат">
                <ChatPreview text="Тут з’являться повідомлення від власників житла, яке ви забронювали." />
            </CabinetSection>

            <CabinetSection
                title="Заброньоване житло"
                items={active}
                visible={1}
                renderItem={(b) => bookingRow(b, false)}
                empty="У вас немає активних бронювань."
            />

            <CabinetSection
                title="Історія"
                items={history}
                visible={2}
                renderItem={(b) => bookingRow(b, true)}
                empty="Історія бронювань порожня."
            />

            <CabinetSection
                title="Список бажань"
                items={favorites}
                visible={1}
                renderItem={(f) => (
                    <div className="rn-cab-wish" key={f.id}>
                        <PropertyListItem property={f.property} />
                    </div>
                )}
                empty="Додавайте житло в обране сердечком — воно з’явиться тут."
            />
        </CabinetLayout>
    );
};

export default Profile;