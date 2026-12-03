import { Link, useNavigate } from 'react-router-dom';
import './Cabinet.css';

const CabinetLayout = ({ sidebar, children }) => {
    const navigate = useNavigate();

    return (
        <div className="rn-cab">
            <div className="rn-cab__top">
                <button type="button" className="rn-cab__back" onClick={() => navigate(-1)}>
                    <span aria-hidden="true">↰</span> Назад
                </button>
                <nav className="rn-cab__crumbs" aria-label="Навігація">
                    <Link to="/">Головна</Link>\<Link to="/search">Варіанти проживання</Link>\<span>Кабінет</span>
                </nav>
            </div>

            <div className="rn-cab__layout">
                {sidebar}
                <div className="rn-cab__main">{children}</div>
            </div>
        </div>
    );
};

export default CabinetLayout;