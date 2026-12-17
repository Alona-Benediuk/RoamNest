import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getOwnerProperties, getOwnerBookings } from '../../api/owner';
import CabinetLayout from '../../components/cabinet/CabinetLayout';
import CabinetSidebar from '../../components/cabinet/CabinetSidebar';
import CabinetSection from '../../components/cabinet/CabinetSection';
import ChatPreview from '../../components/cabinet/ChatPreview';
import OwnerMonthCalendar from '../../components/cabinet/OwnerMonthCalendar';
import useCabinetData, { asList, mainImage } from '../../components/cabinet/useCabinetData';

// Кабінет власника
const OwnerDashboard = () => {
    const { user, profile, setProfile, card, loading, handleLogout } = useCabinetData();
    const [properties, setProperties] = useState([]);
    const [bookings, setBookings] = useState([]);

    useEffect(() => {
        if (!user) return;
        getOwnerProperties(user.id).then((d) => setProperties(asList(d))).catch(() => {});
        getOwnerBookings(user.id).then((d) => setBookings(asList(d))).catch(() => {});
    }, [user]);

    if (loading) return <div className="loader">Завантаження...</div>;
    if (!profile) return <div className="loader">Немає доступу до даних...</div>;

    return (
        <CabinetLayout
            sidebar={
                <CabinetSidebar profile={profile} card={card} onProfileSaved={setProfile} onLogout={handleLogout}>
                    <Link to="/owner/calendar" className="rn-cab-btn">Календар</Link>
                    <Link to="/owner/analytics" className="rn-cab-btn">Аналітика та фінанси</Link>
                    <Link to="/owner/properties/new" className="rn-cab-btn">Створити гніздечко</Link>
                    <span className="rn-cab-btn__hint">Створити оголошення</span>
                </CabinetSidebar>
            }
        >
            <CabinetSection title="Чат">
                <ChatPreview text="Тут з’являться повідомлення від гостей, які забронювали ваше житло." />
            </CabinetSection>

            <CabinetSection
                title="Мої об’єкти"
                items={properties}
                visible={3}
                renderItem={(p) => {
                    const img = mainImage(p);
                    return (
                        <article className="rn-cab-item" key={p.id}>
                            {img ? (
                                <img className="rn-cab-item__img" src={img} alt="" />
                            ) : (
                                <div className="rn-cab-item__img" aria-hidden="true" />
                            )}
                            <div className="rn-cab-item__body">
                                <Link to={`/owner/properties/${p.id}`} className="rn-cab-item__title">
                                    {p.title}
                                </Link>
                                <p className="rn-cab-item__meta">
                                    {[p.city, p.country].filter(Boolean).join(', ')}
                                </p>
                                <p className="rn-cab-item__meta">{p.address}</p>
                                <div className="rn-cab-item__bottom">
                                    <Link
                                        to={`/owner/properties/${p.id}`}
                                        className="rn-cab-item__action rn-cab-item__action--edit"
                                    >
                                        Редагувати
                                    </Link>
                                </div>
                            </div>
                        </article>
                    );
                }}
                empty="У вас поки немає об’єктів. Натисніть «Створити гніздечко», щоб додати."
            />

            <CabinetSection title="Календар">
                <OwnerMonthCalendar properties={properties} bookings={bookings} />
            </CabinetSection>
        </CabinetLayout>
    );
};

export default OwnerDashboard;