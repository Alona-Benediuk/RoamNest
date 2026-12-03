import Icon from '../common/Icon';

const ChatPreview = ({ text }) => (
    <div className="rn-cab-chat">
        <span className="rn-cab-chat__avatar"><Icon name="user" size="60%" /></span>
        <div>
            <p className="rn-cab-chat__name">Повідомлень поки немає</p>
            <p className="rn-cab-chat__text">{text}</p>
        </div>
    </div>
);

export default ChatPreview;