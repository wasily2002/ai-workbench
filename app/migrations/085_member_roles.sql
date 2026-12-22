-- R54：群里「加谁」不是随便起个名，而是要选它是干什么的、能碰哪些工具
ALTER TABLE chat_members ADD COLUMN role TEXT;
ALTER TABLE chat_members ADD COLUMN skills TEXT;
