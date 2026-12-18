#DROP DATABASE youtube;
create database youtube;
use youtube;

CREATE TABLE `subscribed` (
  `user_id` integer NOT NULL,
  `channel_id` integer NOT NULL,
  `created_at` timestamp
);

CREATE TABLE `users` (
  `user_id` integer PRIMARY KEY,
  `username` varchar(255),
  `role` varchar(255),
  `created_at` timestamp
);

CREATE TABLE `channels` (
  `channel_id` integer PRIMARY KEY,
  `user_id` integer NOT NULL,
  `channel_name` varchar(255),
  `description` text COMMENT 'Short description of the channel'
);

CREATE TABLE `posts` (
  `post_id` integer PRIMARY KEY,
  `title` varchar(255),
  `body` text COMMENT 'Content of the post',
  `channel_id` integer NOT NULL,
  `status` varchar(255),
  `created_at` timestamp
);

CREATE TABLE `videos` (
  `video_id`   integer PRIMARY KEY,
  `view_count` integer NOT NULL DEFAULT 0,
  `duration`   integer NOT NULL,          -- length in seconds
  `title`      varchar(255),
  `URL`        varchar(1000),
  `channel_id` integer NOT NULL,
  `created_at` timestamp
);

CREATE TABLE `video_comment` (
  `video_comment_id` integer PRIMARY KEY,
  `title` varchar(255),
  `body` text COMMENT 'Content of the post',
  `user_id` integer NOT NULL,
  `video_id` integer NOT NULL,
  `created_at` timestamp
);

CREATE TABLE `post_comment` (
  `post_comment_id` integer PRIMARY KEY,
  `title` varchar(255),
  `body` text COMMENT 'Content of the post',
  `user_id` integer NOT NULL,
  `post_id` integer NOT NULL,
  `created_at` timestamp
);

ALTER TABLE `subscribed` ADD FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`);

ALTER TABLE `subscribed` ADD FOREIGN KEY (`channel_id`) REFERENCES `channels` (`channel_id`);

ALTER TABLE `channels` ADD FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`);

ALTER TABLE `posts` ADD FOREIGN KEY (`channel_id`) REFERENCES `channels` (`channel_id`);

ALTER TABLE `videos` ADD FOREIGN KEY (`channel_id`) REFERENCES `channels` (`channel_id`);

ALTER TABLE `video_comment` ADD FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`);

ALTER TABLE `video_comment` ADD FOREIGN KEY (`video_id`) REFERENCES `videos` (`video_id`);

ALTER TABLE `post_comment` ADD FOREIGN KEY (`user_id`) REFERENCES `users` (`user_id`);

ALTER TABLE `post_comment` ADD FOREIGN KEY (`post_id`) REFERENCES `posts` (`post_id`);

-- Disable foreign key checks for INSERT
SET FOREIGN_KEY_CHECKS = 0;

INSERT INTO `users` (`user_id`, `username`, `role`)
VALUES
  (0, 'Alice', 'admin'),
  (1, 'Bob', 'moderator'),
  (2, 'Candice', 'moderator'),
  (3, 'David', 'member');
INSERT INTO `subscribed` (`user_id`, `channel_id`, `created_at`)
VALUES
  (1, 0, '2026-01-01'),
  (3, 2, '2026-02-28');
INSERT INTO `posts` (`post_id`, `title`, `channel_id`)
VALUES
  (0, 'Welcome to the forum!', 0),
  (1, 'Guidelines', 1),
  (2, 'Hello all!', 3);

-- Re-enable foreign key checks
SET FOREIGN_KEY_CHECKS = 1;
